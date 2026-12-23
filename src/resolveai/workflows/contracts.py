"""Durable individual-agent orchestration state and application requests."""
from datetime import datetime
from enum import StrEnum
from pydantic import Field
from resolveai.models.domain import Model, Identifier, Text, Backend, Status, utc_now, new_id
from resolveai.agents.contracts import TriageResult, KnowledgeResult, DiagnosticAgentResult, ResolutionResult, ValidationAgentResult
from resolveai.tools.contracts import ApprovalRequest, PolicyDecision, RemediationResult
from resolveai.security.redaction import redact


class Stage(StrEnum):
    INITIALISE = "initialise"
    TRIAGE = "triage"
    CLASSIFY = "classify"
    KNOWLEDGE = "knowledge"
    DIAGNOSTIC = "diagnostic"
    RESOLUTION = "resolution"
    POLICY = "policy"
    APPROVAL = "approval"
    EXECUTE = "execute"
    VERIFY = "verify"
    RESOLVE = "resolve"
    CLOSE = "close"
    CLARIFY = "clarify"
    RESUME_APPROVAL = "resume_approval"
    RESUME_INFO = "resume_info"
    APPLY_INFO = "apply_info"
    ESCALATE = "escalate"
    DONE = "done"


class RunStatus(StrEnum):
    ACTIVE = "active"
    WAITING_INFO = "waiting_info"
    WAITING_APPROVAL = "waiting_approval"
    RECOVERY = "recovery"
    TERMINAL = "terminal"


class WorkflowState(Model):
    id: Identifier = Field(default_factory=new_id)
    ticket_id: Identifier
    target_id: Identifier
    correlation_id: Identifier
    backend: Backend
    incident_version: int
    target_version: int
    incident_status: Status
    stage: Stage = Stage.INITIALISE
    status: RunStatus = RunStatus.ACTIVE
    version: int = 0
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    waiting_until: datetime | None = None
    inflight: bool = False
    triage: TriageResult | None = None
    knowledge: KnowledgeResult | None = None
    diagnostic: DiagnosticAgentResult | None = None
    resolution: ResolutionResult | None = None
    policy: PolicyDecision | None = None
    approval: ApprovalRequest | None = None
    action: RemediationResult | None = None
    validation: ValidationAgentResult | None = None
    questions: list[str] = Field(default_factory=list)
    clarification: Text | None = None
    failure: str | None = None
    budget: dict[str, int | float] = Field(default_factory=dict)

    def escalation_summary(self) -> str:
        reason = self.failure or "WORKFLOW_ESCALATED"
        if reason == "HIGH_RISK_INSUFFICIENT_INFORMATION" and self.triage:
            missing = "; ".join(self.triage.missing_information)
            return redact(f"{reason}: mandatory human review; missing information: {missing}")[:3900]
        return reason


class StartWorkflow(Model):
    ticket_id: Identifier
    actor: Identifier = "SYN-analyst"


class ResumeWorkflow(Model):
    workflow_id: Identifier
    expected_version: int = Field(ge=0)
    actor: Identifier = "SYN-analyst"


class Clarification(ResumeWorkflow):
    information: Text


class ApprovalSubmission(ResumeWorkflow):
    actor: Identifier = "SYN-approver"
    approval_id: Identifier
    approve: bool = Field(strict=True)
