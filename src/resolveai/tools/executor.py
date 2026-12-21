import json
import logging
from datetime import datetime, timedelta
from time import perf_counter

from resolveai.config.settings import Settings
from resolveai.models.domain import AuditEvent, Category, Risk, Status, new_id, utc_now
from resolveai.security.tool_policy import action_digest, evaluate_policy
from resolveai.services.logging import log_event
from resolveai.storage.database import Conflict, Database, Denied, NotFound, StorageError
from resolveai.tools.contracts import (
    ActionLedgerEntry, ApprovalDecision, ApprovalRequest, ApprovalStatus, Decision,
    DiagnosticRequest, DiagnosticResult, ErrorCode, PolicyDecision, ProposedAction,
    RemediationResult, ToolStatus,
)
from resolveai.tools.registry import ToolRegistry
from resolveai.tools.simulator import controls, load_incident, load_target, mutate_target


class BudgetExhausted(Denied):
    pass


def audit(connection, ticket, correlation, event, status="success", *, action=None, invocation=None,
          tool=None, target=None, actor=None, risk=None, approval=None, before=None, after=None,
          error=None, started=None, evidence=None, approval_status=None, policy_decision=None, summary=None):
    record = AuditEvent(ticket_id=ticket, correlation_id=correlation, component="tools",
        event_type=event, status=status, decision_summary=summary or event, action_id=action,
        invocation_id=invocation, tool_name=tool, target_id=target, actor=actor, risk=risk,
        approval_id=approval, before_version=before, after_version=after, error=error,
        evidence_id=evidence, approval_status=approval_status, policy_decision=policy_decision,
        duration_ms=int((perf_counter()-started)*1000) if started is not None else None)
    if connection.execute("SELECT 1 FROM incidents WHERE id=?", (ticket,)).fetchone():
        connection.execute("INSERT INTO audit_events(event_id,ticket_id,payload) VALUES(?,?,?)",
                           (record.event_id, ticket, record.model_dump_json()))
    else:
        log_event(logging.getLogger("resolveai.operations"), record)
    return record.event_id


def run_context(connection, request, *, reserve=False):
    run = connection.execute("SELECT * FROM tool_runs WHERE correlation_id=?", (request.correlation_id,)).fetchone()
    if not run or run["ticket_id"] != request.ticket_id or run["actor"] != "SYN-analyst":
        raise Denied("Untrusted execution context")
    if run["calls"] >= run["max_calls"] or run["active_ms"] >= run["deadline_seconds"]*1000:
        raise BudgetExhausted("Tool budget exhausted")
    if reserve:
        connection.execute("UPDATE tool_runs SET calls=calls+1 WHERE correlation_id=?", (request.correlation_id,))
    return run


def charge_time(connection, request, started):
    connection.execute("UPDATE tool_runs SET active_ms=active_ms+? WHERE correlation_id=? AND ticket_id=?",
                       ((perf_counter()-started)*1000, request.correlation_id, request.ticket_id))


def error_code(exc):
    if isinstance(exc, BudgetExhausted):
        return ErrorCode.BUDGET_EXHAUSTED
    if isinstance(exc, NotFound):
        return ErrorCode.NOT_FOUND
    if isinstance(exc, Conflict):
        return ErrorCode.STALE_STATE
    if isinstance(exc, Denied):
        return ErrorCode.DENIED
    if isinstance(exc, StorageError):
        return ErrorCode.STORAGE_ERROR
    return ErrorCode.INVALID_INPUT


def observation(tool, target, private):
    s = target.state
    return {
        "check_account_status": {"locked": s.locked, "enabled": s.enabled, "privileged": target.privileged,
                                 "identity_verified": s.identity_verified, "reset_complete": s.reset_complete, "auth_ok": s.auth_ok},
        "check_vpn_status": {"connected": s.vpn_connected, "failure_reason": "none" if s.vpn_connected else
                             "network_unreachable" if not s.network_reachable else "authentication" if not s.auth_ok else "tunnel_down"},
        "check_network_connectivity": {"reachable": s.network_reachable, "latency_ms": 20 if s.network_reachable else None},
        "check_database_connectivity": {"reachable": s.database_reachable, "connection_ok": s.connection_ok},
        "inspect_connection_pool": {"active": s.pool_active, "capacity": s.pool_capacity, "healthy": s.pool_healthy},
        "check_application_health": {"running": s.service_running, "healthy": s.service_healthy, "critical": target.criticality == "critical"},
        "check_disk_utilisation": {"used_percent": s.disk_percent, "eligible_temp_bytes": s.eligible_temp_bytes,
                                  "capacity_bytes": s.capacity_bytes},
        "check_email_service_status": {"available": s.email_available, "send_receive_ok": s.send_receive_ok},
        "check_cpu_utilisation": {"cpu_percent": s.cpu_percent, "simulated_cause": "service" if private.cpu_service_caused else None},
    }[tool]


def _action_patch(action, target, private):
    """Private transition catalogue; only executed after transactional policy authorisation."""
    s = target.state
    return {
        "initiate_password_reset": {"reset_requested": True, "reset_complete": True, "auth_ok": True},
        "unlock_eligible_account": {"locked": False, "auth_ok": True},
        "restore_vpn_connection": {"vpn_connected": True},
        "reset_database_pool": {"pool_healthy": True, "pool_active": 0, "connection_ok": True},
        "restart_application_service": {"service_running": True, "service_healthy": True,
                                         **({"cpu_percent": 30.0} if private.cpu_service_caused else {})},
        "clean_temporary_files": {"eligible_temp_bytes": s.eligible_temp_bytes-action.parameters.get("max_bytes", 0),
                                  "disk_percent": max(0., s.disk_percent-100*action.parameters.get("max_bytes", 0)/s.capacity_bytes)},
        "restore_email_service": {"email_available": True, "send_receive_ok": True},
    }[action.tool_id]


def load_approval(connection, approval_id):
    row = connection.execute("SELECT payload FROM approvals WHERE id=?", (approval_id,)).fetchone()
    if not row:
        raise NotFound("Approval unavailable")
    return ApprovalRequest.model_validate_json(row["payload"])


def save_approval(connection, approval):
    connection.execute("UPDATE approvals SET status=?,payload=? WHERE id=?",
                       (approval.status, approval.model_dump_json(), approval.id))


def expire_approval(connection, approval):
    if approval.status in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED) and approval.expires_at <= utc_now():
        approval.status = ApprovalStatus.EXPIRED
        approval.decided_at = utc_now()
        save_approval(connection, approval)
        audit(connection, approval.ticket_id, approval.correlation_id, "approval_expired",
              action=approval.action_id, approval=approval.id, approval_status=approval.status)
    return approval


class ToolExecutor:
    def __init__(self, db: Database, settings: Settings | None = None):
        self.db = db
        self.settings = Settings.model_validate((settings or Settings()).model_dump())
        self.registry = ToolRegistry()
        db.initialize_tools()

    def begin_run(self, ticket_id, actor="SYN-analyst"):
        """Trusted application entry point; caller cannot supply counters or reuse a ticket budget."""
        if actor != "SYN-analyst":
            raise Denied("Unapproved synthetic operator")
        with self.db.transaction() as connection:
            load_incident(connection, ticket_id)
            existing = connection.execute("SELECT correlation_id FROM tool_runs WHERE ticket_id=?", (ticket_id,)).fetchone()
            if existing:
                return existing["correlation_id"]
            correlation = new_id()
            connection.execute("INSERT INTO tool_runs(correlation_id,ticket_id,actor,started_at,calls,rounds,max_calls,max_rounds,deadline_seconds) VALUES(?,?,?,?,?,?,?,?,?)",
                (correlation, ticket_id, actor, utc_now().isoformat(), 0, 0,
                 self.settings.max_tool_calls, self.settings.max_remediation_rounds, self.settings.workflow_deadline))
            return correlation

    def dispatch(self, request):
        """Agent-facing read-only entry point; mutators use execute with a typed proposal."""
        return self.diagnose(request)

    def diagnose(self, request: DiagnosticRequest):
        request = DiagnosticRequest.model_validate(request.model_dump())
        try:
            return self._diagnose(request)
        except StorageError:
            return DiagnosticResult(invocation_id=request.invocation_id, ticket_id=request.ticket_id,
                target_id=request.target_id, correlation_id=request.correlation_id, tool_id=request.tool_id,
                status=ToolStatus.FAILED, started_at=utc_now(), duration_ms=0, error=ErrorCode.STORAGE_ERROR)

    def _diagnose(self, request: DiagnosticRequest):
        request = DiagnosticRequest.model_validate(request.model_dump())
        started, clock = utc_now(), perf_counter()
        with self.db.transaction() as connection:
            target = None
            actor = None
            result_status, error, observed = ToolStatus.OK, None, {}
            audit(connection, request.ticket_id, request.correlation_id, "diagnostic_invocation", "pending",
                  invocation=request.invocation_id, tool=request.tool_id, target=request.target_id,
                  risk=Risk.LOW)
            try:
                run = run_context(connection, request, reserve=True)
                actor = run["actor"]
                definition = self.registry.lookup(request.tool_id)
                if definition.mutating:
                    raise Denied("Mutation through diagnostic interface prohibited")
                self.registry.validate_parameters(request.tool_id, request.parameters)
                incident = load_incident(connection, request.ticket_id)
                target = load_target(connection, incident, request.target_id)
                private = controls(connection, target.id)
                if target.version != request.expected_state_version:
                    raise Conflict("Target version changed")
                if target.type not in definition.target_types:
                    raise Denied("Unsupported target type")
                fault = private.failure
                post_action_fault = (fault and fault.stage == "verification" and fault.code == "OBSERVATION_UNAVAILABLE"
                    and connection.execute("SELECT 1 FROM action_ledger WHERE ticket_id=? AND status='OK'",
                                          (request.ticket_id,)).fetchone())
                if fault and (fault.stage == "diagnostic" or post_action_fault) and fault.tool == request.tool_id:
                    result_status, error = ToolStatus.FAILED, ErrorCode.SIMULATED_FAILURE
                else:
                    observed = observation(request.tool_id, target, private)
            except (Denied, NotFound, Conflict, ValueError) as exc:
                error = error_code(exc)
                result_status = ToolStatus.DENIED if isinstance(exc, Denied) else ToolStatus.FAILED
            result = DiagnosticResult(invocation_id=request.invocation_id, ticket_id=request.ticket_id,
                target_id=request.target_id, correlation_id=request.correlation_id, tool_id=request.tool_id,
                target_version=target.version if target else None, status=result_status, observations=observed,
                started_at=started, duration_ms=int((perf_counter()-clock)*1000), error=error)
            if target:
                connection.execute("INSERT INTO diagnostic_results VALUES(?,?,?,?,?)",
                    (result.result_id, request.ticket_id, request.target_id, request.correlation_id, result.model_dump_json()))
            audit(connection, request.ticket_id, request.correlation_id, "diagnostic_result",
                  "success" if result.status == ToolStatus.OK else "denied" if result.status == ToolStatus.DENIED else "failed",
                  invocation=request.invocation_id, tool=request.tool_id, target=request.target_id,
                  error=error, started=clock, evidence=result.result_id, actor=actor, risk=Risk.LOW)
            charge_time(connection, request, clock)
            return result

    def policy(self, action: ProposedAction, approval_id=None):
        action = ProposedAction.model_validate(action.model_dump())
        with self.db.transaction() as connection:
            try:
                run = run_context(connection, action)
                approval = expire_approval(connection, load_approval(connection, approval_id)) if approval_id else None
                decision = evaluate_policy(connection, action, run["actor"], approval)
                if run["rounds"] >= run["max_rounds"]:
                    decision = decision.model_copy(update={"decision": Decision.DENY, "reason": "BUDGET_EXHAUSTED"})
            except (Denied, NotFound) as exc:
                decision = PolicyDecision(decision=Decision.DENY, reason=error_code(exc), risk=Risk.PROHIBITED,
                                          digest=action_digest(action, "SYN-analyst"))
            self._audit_policy(connection, action, decision)
            return decision

    @staticmethod
    def _audit_policy(connection, action, decision):
        audit(connection, action.ticket_id, action.correlation_id, "proposed_remediation", "pending",
              action=action.action_id, tool=action.tool_id, target=action.target_id)
        audit(connection, action.ticket_id, action.correlation_id, "policy_denial" if decision.decision == Decision.DENY else "policy_decision",
              "denied" if decision.decision == Decision.DENY else "pending" if decision.decision == Decision.REQUIRE_APPROVAL else "success",
              action=action.action_id, tool=action.tool_id, target=action.target_id, risk=decision.risk,
              policy_decision=decision.decision, summary=decision.reason)

    def request_approval(self, action: ProposedAction, ttl_seconds=86400):
        action = ProposedAction.model_validate(action.model_dump())
        if not isinstance(ttl_seconds, int) or not 1 <= ttl_seconds <= 86400:
            raise Denied("Invalid approval expiry")
        denied = False
        approval = None
        with self.db.transaction() as connection:
            run = run_context(connection, action)
            decision = evaluate_policy(connection, action, run["actor"])
            self._audit_policy(connection, action, decision)
            if decision.decision != Decision.REQUIRE_APPROVAL or run["rounds"] >= run["max_rounds"]:
                denied = True
            else:
                rows = connection.execute("SELECT payload FROM approvals WHERE action_id=?", (action.action_id,)).fetchall()
                for row in rows:
                    prior = expire_approval(connection, ApprovalRequest.model_validate_json(row["payload"]))
                    if prior.digest != decision.digest or prior.status in (ApprovalStatus.CONSUMED, ApprovalStatus.REJECTED):
                        denied = True
                    elif prior.status in (ApprovalStatus.PENDING, ApprovalStatus.APPROVED):
                        approval = prior
                if approval is None and not denied:
                    approval = ApprovalRequest(ticket_id=action.ticket_id, action_id=action.action_id,
                target_id=action.target_id, correlation_id=action.correlation_id, tool_id=action.tool_id,
                parameters=action.parameters, target_version=action.expected_state_version, requester=run["actor"],
                digest=decision.digest, expires_at=utc_now()+timedelta(seconds=ttl_seconds), action=action)
                    connection.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?)",
                        (approval.id, approval.ticket_id, approval.action_id, approval.digest, approval.status, approval.model_dump_json()))
                    audit(connection, action.ticket_id, action.correlation_id, "approval_request", "pending",
                          action=action.action_id, approval=approval.id, actor=run["actor"], risk=decision.risk,
                          approval_status=approval.status)
        if denied:
            raise Denied("Action is not eligible for approval")
        return approval

    def get_approval(self, approval_id):
        with self.db.transaction() as connection:
            return expire_approval(connection, load_approval(connection, approval_id))

    def decide_approval(self, decision: ApprovalDecision, actor: str):
        decision = ApprovalDecision.model_validate(decision.model_dump())
        rejected = False
        with self.db.transaction() as connection:
            approval = expire_approval(connection, load_approval(connection, decision.approval_id))
            if actor != "SYN-approver" or actor == approval.requester or approval.status != ApprovalStatus.PENDING:
                rejected = True
            elif decision.approve:
                try:
                    run = run_context(connection, approval.action)
                    rejected = (run["rounds"] >= run["max_rounds"] or
                                evaluate_policy(connection, approval.action, approval.requester).decision != Decision.REQUIRE_APPROVAL)
                except Denied:
                    rejected = True
            if not rejected:
                approval.status = ApprovalStatus.APPROVED if decision.approve else ApprovalStatus.REJECTED
                approval.approver, approval.decided_at = actor, utc_now()
                save_approval(connection, approval)
            audit(connection, approval.ticket_id, approval.correlation_id, "approval_decision",
                  "denied" if rejected else "success", action=approval.action_id, approval=approval.id,
                  actor=actor if actor in ("SYN-analyst", "SYN-approver") else None, approval_status=approval.status)
        if rejected:
            raise Denied("Approval decision rejected")
        return approval

    def execute(self, action: ProposedAction, approval_id=None):
        action = ProposedAction.model_validate(action.model_dump())
        try:
            return self._execute(action, approval_id)
        except (StorageError, ValueError) as exc:
            # Transaction rollback has already restored target, approval and ledger.
            code = error_code(exc)
            try:
                with self.db.transaction() as connection:
                    audit(connection, action.ticket_id, action.correlation_id, "remediation_failed", "failed",
                          action=action.action_id, error=code)
            except StorageError:
                pass
            return RemediationResult(action_id=action.action_id, invocation_id=action.invocation_id,
                ticket_id=action.ticket_id, target_id=action.target_id, correlation_id=action.correlation_id,
                tool_id=action.tool_id, status=ToolStatus.FAILED, error=code,
                started_at=utc_now(), duration_ms=0)

    def _execute(self, action, approval_id):
        clock, started = perf_counter(), utc_now()
        with self.db.transaction() as connection:
            digest = action_digest(action, "SYN-analyst")
            def result(status, error=None, risk=Risk.PROHIBITED, before=None, after=None, changed=None, audit_id=None):
                charge_time(connection, action, clock)
                return RemediationResult(action_id=action.action_id, invocation_id=action.invocation_id,
                    ticket_id=action.ticket_id, target_id=action.target_id, correlation_id=action.correlation_id,
                    tool_id=action.tool_id, status=status, error=error, risk=risk, approval_id=approval_id,
                    before_version=before, after_version=after, changed_fields=changed or [], started_at=started,
                    duration_ms=int((perf_counter()-clock)*1000), audit_id=audit_id)
            prior = connection.execute("SELECT payload FROM action_ledger WHERE id=?", (action.action_id,)).fetchone()
            if prior:
                entry = ActionLedgerEntry.model_validate_json(prior["payload"])
                if entry.digest != digest:
                    audit(connection, action.ticket_id, action.correlation_id, "duplicate_conflict", "denied", action=action.action_id,
                          invocation=action.invocation_id, tool=action.tool_id, target=action.target_id)
                    return result(ToolStatus.DENIED, ErrorCode.CONFLICT)
                try:
                    run_context(connection, action, reserve=True)
                except Denied:
                    # Cached outcome is safe even when further execution is exhausted.
                    pass
                audit(connection, action.ticket_id, action.correlation_id, "duplicate_prevented", "success", action=action.action_id,
                      invocation=action.invocation_id, tool=action.tool_id, target=action.target_id)
                return entry.result.model_copy(update={"status": ToolStatus.ALREADY_APPLIED}) if entry.result.status == ToolStatus.OK else entry.result
            try:
                run = run_context(connection, action, reserve=True)
                self.registry.validate_parameters(action.tool_id, action.parameters)
                incident = load_incident(connection, action.ticket_id)
                target = load_target(connection, incident, action.target_id)
                private = controls(connection, target.id)
                approval = expire_approval(connection, load_approval(connection, approval_id)) if approval_id else None
            except (Denied, Conflict, NotFound, ValueError) as exc:
                audit(connection, action.ticket_id, action.correlation_id, "remediation_denied", "denied",
                      action=action.action_id, error=error_code(exc), started=clock)
                return result(ToolStatus.DENIED, error_code(exc))
            decision = evaluate_policy(connection, action, run["actor"], approval)
            self._audit_policy(connection, action, decision)
            step = f"{action.plan_version}:{action.plan_step_id}"
            if connection.execute("SELECT 1 FROM action_ledger WHERE correlation_id=? AND step_key=?",
                                  (action.correlation_id, step)).fetchone():
                audit(connection, action.ticket_id, action.correlation_id, "duplicate_step", "denied", action=action.action_id)
                return result(ToolStatus.DENIED, ErrorCode.CONFLICT)
            def record(outcome):
                entry = ActionLedgerEntry(action=action, digest=digest, actor=run["actor"], result=outcome)
                connection.execute("INSERT INTO action_ledger VALUES(?,?,?,?,?,?,?,?)",
                    (action.action_id, action.ticket_id, action.target_id, action.correlation_id, digest,
                     step, outcome.status, entry.model_dump_json()))
                return outcome
            if decision.decision == Decision.REQUIRE_APPROVAL:
                audit(connection, action.ticket_id, action.correlation_id, "approval_required", "pending", action=action.action_id)
                return result(ToolStatus.DENIED, ErrorCode.DENIED, decision.risk, target.version, target.version)
            if decision.decision != Decision.ALLOW or run["rounds"] >= run["max_rounds"]:
                code = ErrorCode.BUDGET_EXHAUSTED if run["rounds"] >= run["max_rounds"] else ErrorCode.DENIED
                audit_id = audit(connection, action.ticket_id, action.correlation_id, "remediation_denied", "denied",
                                 action=action.action_id, error=code, started=clock)
                return record(result(ToolStatus.DENIED, code, decision.risk, target.version, target.version, audit_id=audit_id))
            if run["active_ms"] + (perf_counter()-clock)*1000 >= run["deadline_seconds"]*1000:
                return record(result(ToolStatus.DENIED, ErrorCode.BUDGET_EXHAUSTED, decision.risk, target.version, target.version))
            connection.execute("UPDATE tool_runs SET rounds=rounds+1 WHERE correlation_id=?", (action.correlation_id,))
            audit(connection, action.ticket_id, action.correlation_id, "remediation_attempt", "pending",
                  action=action.action_id, tool=action.tool_id, target=target.id, risk=decision.risk, actor=run["actor"])
            if decision.risk == Risk.HIGH:
                approval.status = ApprovalStatus.CONSUMED
                save_approval(connection, approval)
                audit(connection, action.ticket_id, action.correlation_id, "approval_consumed",
                      action=action.action_id, approval=approval.id, approval_status=approval.status)
            patch = _action_patch(action, target, private)
            failed = private.failure and private.failure.stage == "remediation" and private.failure.tool == action.tool_id
            if failed:
                # A trusted partial-failure fixture may apply a subset of the intended transition.
                patch = {key: value for key, value in private.failure.partial_state.items() if key in patch and value == patch[key]}
            changed = {key: value for key, value in patch.items() if getattr(target.state, key) != value}
            updated = mutate_target(connection, target, changed) if changed else target
            status = ToolStatus.FAILED if failed else ToolStatus.OK
            if failed and changed:
                audit(connection, action.ticket_id, action.correlation_id, "partial_state_mutation_committed",
                      action=action.action_id, tool=action.tool_id, target=target.id,
                      before=target.version, after=updated.version, approval=approval_id)
            audit_id = audit(connection, action.ticket_id, action.correlation_id,
                "remediation_failed" if failed else "state_mutation_committed", "failed" if failed else "success",
                action=action.action_id, tool=action.tool_id, target=target.id, risk=decision.risk,
                before=target.version, after=updated.version, approval=approval_id,
                actor=run["actor"], error=ErrorCode.SIMULATED_FAILURE if failed else None, started=clock)
            return record(result(status, ErrorCode.SIMULATED_FAILURE if failed else None, decision.risk,
                                 target.version, updated.version, sorted(changed), audit_id))
