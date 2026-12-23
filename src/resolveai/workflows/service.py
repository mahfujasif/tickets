"""Phase 06 application service and conditional LangGraph orchestration."""
from datetime import timedelta
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

from resolveai.agents.audit import AgentAuditLogger
from resolveai.agents.capabilities import trusted_context, diagnostic_reader, action_reader
from resolveai.agents.gateway import LLMGateway, Failure, TransportFailure
from resolveai.agents.individual import TriageAgent, KnowledgeAgent, DiagnosticAgent, ResolutionAgent, ValidationAgent, suspicious
from resolveai.config.settings import Settings
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import Backend, IncidentPatch, Status, utc_now
from resolveai.rag.repository import KnowledgeRepository
from resolveai.rag.service import KnowledgeRetrievalService
from resolveai.security.redaction import redact
from resolveai.security.tool_policy import action_digest
from resolveai.storage.database import Conflict, Denied, StorageError
from resolveai.tools.contracts import ApprovalDecision, ApprovalStatus, Decision, ToolStatus, ActionLedgerEntry
from resolveai.tools.executor import ToolExecutor
from resolveai.tools.registry import required_diagnostics
from resolveai.tools.verification import VerificationService
from resolveai.workflows.budget import DurableBudget
from resolveai.workflows.contracts import WorkflowState, Stage, RunStatus, StartWorkflow, ResumeWorkflow, Clarification, ApprovalSubmission
from resolveai.workflows.store import WorkflowStore


class GraphState(TypedDict):
    workflow: dict


class WorkflowService:
    def __init__(self, db, transport, settings=None, adapter=None, *, fault=None):
        self.db = db
        self.settings = Settings.model_validate((settings or Settings()).model_dump())
        self.adapter = adapter if adapter is not None else SQLiteIncidentAdapter(db)
        if self.settings.incident_backend == Backend.SERVICENOW and adapter is None:
            raise Denied("Explicit remote adapter required")
        self.transport = transport
        self.store = WorkflowStore(db)
        self.executor = ToolExecutor(db, self.settings)
        self.verification = VerificationService(db)
        self.fault = fault or (lambda stage: None)

    def status(self, workflow_id):
        return self.store.get(workflow_id)

    def timeline(self, workflow_id):
        return self.store.timeline(workflow_id)

    def outcome(self, workflow_id):
        return self.status(workflow_id)

    def start(self, request: StartWorkflow):
        request = StartWorkflow.model_validate(request.model_dump())
        if request.actor != "SYN-analyst":
            raise Denied("Unapproved workflow actor")
        with self.store.lock(request.ticket_id):
            existing = self.store.by_ticket(request.ticket_id)
            if existing:
                return existing
            incident = self.adapter.get_incident(request.ticket_id)
            if incident.backend != self.settings.incident_backend or incident.status not in (Status.NEW, Status.IN_PROGRESS):
                raise Denied("Incident backend or lifecycle unavailable")
            correlation = self.executor.begin_run(incident.id)
            context = trusted_context(self.db, incident.id, correlation, "SYN-initial")
            state = WorkflowState(ticket_id=incident.id, target_id=incident.target_id, correlation_id=correlation,
                backend=incident.backend, incident_version=incident.version, target_version=context.target_version,
                incident_status=incident.status)
            state = self.store.create(state, {"deadline": self.settings.workflow_deadline,
                "max_requests": self.settings.max_llm_requests, "max_nodes": self.settings.max_graph_nodes})
        return self.resume(ResumeWorkflow(workflow_id=state.id, expected_version=state.version))

    def _check(self, request):
        state = self.store.get(request.workflow_id)
        if request.actor != "SYN-analyst" or state.version != request.expected_version:
            raise Conflict("Workflow owner or checkpoint version mismatch")
        return state

    def resume(self, request: ResumeWorkflow):
        request = ResumeWorkflow.model_validate(request.model_dump())
        with self.store.lock(request.workflow_id):
            state = self._check(request)
            if state.status == RunStatus.TERMINAL:
                return state
            if state.status == RunStatus.WAITING_INFO:
                if not state.waiting_until or utc_now() < state.waiting_until:
                    return state
                state.failure, state.stage = "CLARIFICATION_EXPIRED", Stage.ESCALATE
            elif state.status == RunStatus.WAITING_APPROVAL:
                approval = self.executor.get_approval(state.approval.id)
                if approval.status == ApprovalStatus.PENDING:
                    return state
                state.approval = approval
                if approval.status != ApprovalStatus.APPROVED:
                    state.failure, state.stage = "APPROVAL_"+approval.status.value.upper(), Stage.ESCALATE
                else:
                    state.stage = Stage.POLICY
            elif state.status == RunStatus.RECOVERY or state.inflight:
                recovery_budget = DurableBudget(self.store, state, self.settings)
                recovery_budget.start()
                try:
                    reconciled = self._reconcile(state)
                finally:
                    recovery_budget.pause()
                if not reconciled:
                    return self.store.get(state.id)
            state.status = RunStatus.ACTIVE
            state.waiting_until = None
            self.store.save(state, "workflow_resumed")
            return self._run(state)

    def recover(self, request: ResumeWorkflow):
        return self.resume(request)

    def submit_clarification(self, request: Clarification):
        request = Clarification.model_validate(request.model_dump())
        with self.store.lock(request.workflow_id):
            state = self._check(request)
            if state.status != RunStatus.WAITING_INFO or not state.waiting_until or utc_now() >= state.waiting_until:
                raise Denied("Clarification unavailable or expired")
            if suspicious(request.information) or len(self.adapter.get_incident(state.ticket_id).description) + len(request.information) + 16 > 4000:
                raise Denied("Unsafe clarification")
            state.clarification = redact(request.information)
            state.stage, state.status = Stage.APPLY_INFO, RunStatus.ACTIVE
            state.waiting_until = None
            self.store.save(state, "clarification_submitted")
        return self.resume(ResumeWorkflow(workflow_id=state.id, expected_version=state.version))

    def submit_approval(self, request: ApprovalSubmission):
        request = ApprovalSubmission.model_validate(request.model_dump())
        with self.store.lock(request.workflow_id):
            state = self.store.get(request.workflow_id)
            if (state.version != request.expected_version or state.status != RunStatus.WAITING_APPROVAL
                    or not state.approval or state.approval.id != request.approval_id):
                raise Conflict("Approval does not match workflow checkpoint")
            state.approval = self.executor.decide_approval(ApprovalDecision(approval_id=request.approval_id,
                approve=request.approve), request.actor)
            self.store.save(state, "workflow_approval_decision")
        return state

    def _context(self, state):
        incident = self.adapter.get_incident(state.ticket_id)
        if incident.backend != state.backend or incident.target_id != state.target_id or incident.version != state.incident_version:
            raise Conflict("Incident version or scope changed")
        context = trusted_context(self.db, state.ticket_id, state.correlation_id, state.id)
        if context.target_version != state.target_version:
            raise TransportFailure(Failure.CONTRADICTORY_EVIDENCE)
        return context

    def _transition(self, state, desired, operation=None, verification=None):
        incident = self.adapter.get_incident(state.ticket_id)
        if incident.target_id != state.target_id or incident.backend != state.backend:
            raise Denied("Incident scope changed")
        if incident.status == desired:
            if incident.version not in (state.incident_version, state.incident_version+1):
                raise Conflict("Unexpected incident version")
            if verification and incident.verification_id != verification:
                raise Denied("Lifecycle evidence mismatch")
        else:
            if incident.version != state.incident_version:
                raise Conflict("Incident version changed")
            incident = operation(incident.version) if operation else self.adapter.transition(state.ticket_id, desired, incident.version)
        state.incident_version, state.incident_status = incident.version, incident.status

    def _patch(self, state, patch):
        incident = self.adapter.get_incident(state.ticket_id)
        changes = patch.model_dump(exclude_unset=True)
        if incident.target_id != state.target_id or incident.backend != state.backend:
            raise Denied("Incident scope changed")
        if all(getattr(incident, name) == value for name, value in changes.items()):
            if incident.version not in (state.incident_version, state.incident_version+1):
                raise Conflict("Unexpected incident version")
        else:
            if incident.version != state.incident_version:
                raise Conflict("Incident changed")
            incident = self.adapter.update_incident(state.ticket_id, patch, incident.version)
        state.incident_version = incident.version

    def _ledger(self, state):
        if not state.resolution or not state.resolution.structured:
            return None
        action = state.resolution.structured.proposal
        with self.db.transaction() as c:
            row = c.execute("SELECT payload FROM action_ledger WHERE id=?", (action.action_id,)).fetchone()
        if row:
            entry = ActionLedgerEntry.model_validate_json(row["payload"])
            if entry.digest != action_digest(action, "SYN-analyst") or entry.action.correlation_id != state.correlation_id:
                raise Denied("Ledger mismatch")
            return entry.result
        return None

    def _reconcile(self, state):
        try:
            with self.db.transaction() as c:
                rows = c.execute("SELECT operation_id,status FROM remote_updates WHERE ticket_id=? AND status!='confirmed'", (state.ticket_id,)).fetchall()
            for row in rows:
                if row["status"] not in ("pending", "sent", "uncertain") or not hasattr(self.adapter, "reconcile"):
                    raise Conflict("Remote update requires review")
                self.adapter.reconcile(row["operation_id"])
            # Read-only agent work interrupted before checkpoint is not replayed.
            if state.inflight and state.stage in (Stage.TRIAGE, Stage.KNOWLEDGE, Stage.DIAGNOSTIC, Stage.RESOLUTION, Stage.VERIFY):
                state.failure, state.stage = "INTERRUPTED_AGENT", Stage.ESCALATE
            if state.failure in ("PERSISTENCE_OR_SCOPE_FAILURE", "UNEXPECTED_FAILURE"):
                state.failure = None
            state.inflight = False
            self.store.save(state, "workflow_reconciled")
            return True
        except (StorageError, ValueError):
            state.status = RunStatus.RECOVERY
            self.store.save(state, "reconciliation_pending")
            return False

    def _agents(self, budget):
        logger = AgentAuditLogger(self.db)
        gateway = LLMGateway(self.settings, self.transport, budget, logger)
        repository = KnowledgeRepository.load(self.settings.dataset_path / "knowledge_base/articles.json")
        retrieval = KnowledgeRetrievalService.from_settings(self.settings)
        reader = diagnostic_reader(self.db)
        return {Stage.TRIAGE: TriageAgent(gateway, budget, logger),
            Stage.KNOWLEDGE: KnowledgeAgent(retrieval.retrieve, repository.get, repository.version, budget, logger),
            Stage.DIAGNOSTIC: DiagnosticAgent(gateway, budget, self.executor.diagnose, reader, logger),
            Stage.RESOLUTION: ResolutionAgent(gateway, budget, reader, self.executor.policy, logger),
            Stage.VERIFY: ValidationAgent(budget, action_reader(self.db), reader, self.verification.verify, self.executor.diagnose, logger)}

    def _run(self, state):
        budget = DurableBudget(self.store, state, self.settings)
        budget.start()
        try:
            graph = self.build_graph(budget)
            result = graph.invoke({"workflow": state.model_dump(mode="json")}, config={"recursion_limit": 45})
            WorkflowState.model_validate(result["workflow"])
        except Exception:
            state = self.store.get(state.id)
            state.status = RunStatus.RECOVERY
            state.failure = "UNEXPECTED_FAILURE"
            self.store.save(state, "recovery_required")
        finally:
            budget.pause()
        return self.store.get(state.id)

    def build_graph(self, budget):
        agents = self._agents(budget)
        graph = StateGraph(GraphState)
        stages = [stage for stage in Stage if stage != Stage.DONE]
        def route(raw):
            state = WorkflowState.model_validate(raw["workflow"])
            return END if state.status != RunStatus.ACTIVE or state.stage == Stage.DONE else state.stage.value
        def node(stage):
            def execute(raw):
                state = WorkflowState.model_validate(raw["workflow"])
                state.inflight = True
                self.store.save(state, "node_entered")
                try:
                    # Escalation persistence is allowed to fail closed when the active budget is exhausted.
                    if stage != Stage.ESCALATE:
                        budget.enter_node()
                    self._step(state, stage, agents, budget)
                    self.fault(stage)
                    state.inflight = False
                    self.store.save(state, "node_completed")
                except TransportFailure as exc:
                    state.failure, state.stage = exc.code.value, Stage.ESCALATE
                    state.inflight = False
                    self.store.save(state, "budget_or_agent_failure")
                except (StorageError, ValueError):
                    state = self.store.get(state.id)
                    state.failure = "PERSISTENCE_OR_SCOPE_FAILURE"
                    state.status = RunStatus.RECOVERY
                    self.store.save(state, "recovery_required")
                except Exception:
                    state = self.store.get(state.id)
                    state.failure = "UNEXPECTED_FAILURE"
                    state.status = RunStatus.RECOVERY
                    self.store.save(state, "recovery_required")
                return {"workflow": state.model_dump(mode="json")}
            return execute
        routing = {stage.value: stage.value for stage in stages}
        routing[END] = END
        for stage in stages:
            graph.add_node(stage.value, node(stage))
            graph.add_conditional_edges(stage.value, route, routing)
        graph.add_conditional_edges(START, route, routing)
        return graph.compile()

    def _fail(self, state, reason):
        state.failure, state.stage = str(reason), Stage.ESCALATE

    def _step(self, s, stage, agents, budget):
        if stage == Stage.INITIALISE:
            self._transition(s, Status.IN_PROGRESS)
            s.stage = Stage.TRIAGE
        elif stage == Stage.TRIAGE:
            context = self._context(s)
            s.triage = agents[stage].run(context)
            if s.triage.status == "OK":
                s.stage = Stage.CLASSIFY
            elif s.triage.disposition.value == "await_information":
                s.questions = s.triage.structured.clarification_questions or s.triage.missing_information
                # Triage has already validated and normalised severity against trusted context.
                if context.critical_floor or s.triage.structured.severity.value in ("S1", "S2"):
                    s.stage = Stage.CLASSIFY
                else:
                    s.stage = Stage.CLARIFY
            else:
                self._fail(s, s.triage.error)
        elif stage == Stage.CLASSIFY:
            result = s.triage.structured
            self._patch(s, IncidentPatch(category=result.category, severity=result.severity, priority=result.priority))
            if s.triage.disposition.value == "await_information":
                self._fail(s, "HIGH_RISK_INSUFFICIENT_INFORMATION")
            else:
                s.stage = Stage.KNOWLEDGE
        elif stage == Stage.KNOWLEDGE:
            s.knowledge = agents[stage].run(self._context(s), s.triage)
            if s.knowledge.status == "OK":
                s.stage = Stage.DIAGNOSTIC
            else:
                self._fail(s, s.knowledge.error)
        elif stage == Stage.DIAGNOSTIC:
            s.diagnostic = agents[stage].run(self._context(s), s.knowledge.structured)
            if s.diagnostic.status == "OK":
                s.stage = Stage.RESOLUTION
            else:
                self._fail(s, s.diagnostic.error)
        elif stage == Stage.RESOLUTION:
            s.resolution = agents[stage].run(self._context(s), s.knowledge.structured, s.diagnostic)
            if s.resolution.status == "OK":
                s.stage = Stage.POLICY
            else:
                self._fail(s, s.resolution.error)
        elif stage == Stage.POLICY:
            self._context(s)
            action = s.resolution.structured.proposal
            s.policy = self.executor.policy(action, s.approval.id if s.approval else None)
            if s.policy.decision == Decision.ALLOW:
                s.stage = Stage.RESUME_APPROVAL if s.incident_status == Status.AWAITING_APPROVAL else Stage.EXECUTE

            elif s.policy.decision == Decision.REQUIRE_APPROVAL and not s.approval:
                s.stage = Stage.APPROVAL
            else:
                self._fail(s, s.policy.reason)
        elif stage == Stage.RESUME_APPROVAL:
            self._transition(s, Status.IN_PROGRESS)
            s.stage = Stage.EXECUTE
        elif stage == Stage.APPROVAL:
            s.approval = self.executor.request_approval(s.resolution.structured.proposal)
            self._transition(s, Status.AWAITING_APPROVAL)
            s.waiting_until = s.approval.expires_at
            s.status = RunStatus.WAITING_APPROVAL
        elif stage == Stage.EXECUTE:
            action = s.resolution.structured.proposal
            prior = self._ledger(s)
            if prior is None:
                self._context(s)
                remaining = budget.snapshot()
                limits = self.store.budget(s.id)
                with self.db.transaction() as connection:
                    tool_limits = connection.execute("SELECT max_calls,max_rounds FROM tool_runs WHERE correlation_id=?", (s.correlation_id,)).fetchone()
                required = len(required_diagnostics(action.tool_id, self._context(s).target_type))
                if (remaining["tool_calls"]+1+required > tool_limits["max_calls"]
                        or remaining["remediation_rounds"] >= tool_limits["max_rounds"]
                        or remaining["node_visits"]+3 > limits["max_nodes"] or budget.remaining < 1):
                    self._fail(s, Failure.BUDGET_EXHAUSTED)
                    return
                decision = self.executor.policy(action, s.approval.id if s.approval else None)
                if decision.decision != Decision.ALLOW:
                    self._fail(s, decision.reason)
                    return
                prior = self.executor.execute(action, s.approval.id if s.approval else None)
            s.action = prior
            if s.approval:
                s.approval = self.executor.get_approval(s.approval.id)
            if prior.status == ToolStatus.OK:
                s.target_version = prior.after_version
                s.stage = Stage.VERIFY
            else:
                self._fail(s, prior.error or "EXECUTION_FAILED")
        elif stage == Stage.VERIFY:
            s.validation = agents[stage].run(self._context(s), s.action.action_id)
            if s.validation.status == "OK" and s.validation.structured.verification.passed:
                s.stage = Stage.RESOLVE
            else:
                self._fail(s, s.validation.error or "VERIFICATION_FAILED")
        elif stage in (Stage.RESOLVE, Stage.CLOSE):
            identifier = s.validation.structured.verification.id
            operation = self.adapter.resolve_incident if stage == Stage.RESOLVE else self.adapter.close_incident
            self._transition(s, Status.RESOLVED if stage == Stage.RESOLVE else Status.CLOSED,
                lambda version: operation(s.ticket_id, identifier, version), identifier)
            s.stage = Stage.CLOSE if stage == Stage.RESOLVE else Stage.DONE
            if s.stage == Stage.DONE:
                s.status = RunStatus.TERMINAL
        elif stage == Stage.CLARIFY:
            self._transition(s, Status.AWAITING_INFO)
            s.waiting_until = utc_now()+timedelta(hours=24)
            s.status = RunStatus.WAITING_INFO
        elif stage == Stage.APPLY_INFO:
            incident = self.adapter.get_incident(s.ticket_id)
            # Stable suffix makes an already committed clarification patch recognisable.
            suffix = "\nClarification: "+s.clarification
            description = incident.description if incident.description.endswith(suffix) else incident.description+suffix
            self._patch(s, IncidentPatch(description=description))
            s.stage = Stage.RESUME_INFO
        elif stage == Stage.RESUME_INFO:
            self._transition(s, Status.IN_PROGRESS)
            s.triage = s.knowledge = s.diagnostic = s.resolution = None
            s.clarification, s.questions = None, []
            s.stage = Stage.TRIAGE
        elif stage == Stage.ESCALATE:
            self._transition(s, Status.ESCALATED, lambda version: self.adapter.escalate_incident(
                s.ticket_id, s.escalation_summary(), "SYN-escalation", version))
            s.stage, s.status = Stage.DONE, RunStatus.TERMINAL
