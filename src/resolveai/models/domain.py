from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,100}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


def utc_now():
    return datetime.now(timezone.utc)


def new_id():
    return str(uuid4())


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, validate_assignment=True)

    @field_validator("*")
    @classmethod
    def utc_dates(cls, value):
        if isinstance(value, datetime):
            if value.tzinfo is None:
                raise ValueError("Timestamp must be timezone aware")
            return value.astimezone(timezone.utc)
        return value


class Category(StrEnum):
    PASSWORD_RESET = "password_reset"
    ACCOUNT_LOCKOUT = "account_lockout"
    VPN = "vpn_connectivity"
    DATABASE = "database_connection_failure"
    APPLICATION = "application_unavailability"
    DISK = "disk_space_exhaustion"
    EMAIL = "email_connectivity"
    CPU = "high_cpu_utilisation"
    UNKNOWN = "unknown"


class Severity(StrEnum):
    S1 = "S1"
    S2 = "S2"
    S3 = "S3"
    S4 = "S4"


class Priority(StrEnum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class Status(StrEnum):
    NEW = "NEW"
    IN_PROGRESS = "IN_PROGRESS"
    AWAITING_INFO = "AWAITING_INFO"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"
    ESCALATED = "ESCALATED"


class Backend(StrEnum):
    SQLITE = "sqlite"
    SERVICENOW = "servicenow"


class Risk(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    PROHIBITED = "PROHIBITED"


class IncidentInput(Model):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    description: Text
    caller: Identifier
    target_id: Identifier


class Incident(IncidentInput):
    id: Identifier = Field(default_factory=new_id)
    number: Identifier
    backend: Backend = Backend.SQLITE
    category: Category | None = None
    severity: Severity | None = None
    priority: Priority | None = None
    status: Status = Status.NEW
    assignment_group: Identifier | None = None
    assignee: Identifier | None = None
    escalation_reason: Text | None = None
    verification_id: Identifier | None = None
    version: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    resolved_at: datetime | None = None
    closed_at: datetime | None = None
    remote_sys_id: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")] | None = None
    remote_number: Identifier | None = None


class IncidentPatch(Model):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    description: Text | None = None
    category: Category | None = None
    severity: Severity | None = None
    priority: Priority | None = None


class IncidentFilter(Model):
    status: Status | None = None
    category: Category | None = None
    page: int = Field(default=1, ge=1, le=10)
    page_size: int = Field(default=50, ge=1, le=50)


class WorkNote(Model):
    event_id: Identifier = Field(default_factory=new_id)
    incident_id: Identifier
    author: Identifier = "resolveai"
    kind: Identifier = "work"
    text: Text
    timestamp: datetime = Field(default_factory=utc_now)


class AuditEvent(Model):
    event_id: Identifier = Field(default_factory=new_id)
    correlation_id: Identifier
    ticket_id: Identifier
    component: Identifier
    event_type: Identifier
    status: Literal["success", "failed", "pending", "denied"]
    decision_summary: Text
    timestamp: datetime = Field(default_factory=utc_now)
    error: str | None = None
    duration_ms: int | None = Field(default=None, ge=0)
    action_id: Identifier | None = None
    invocation_id: Identifier | None = None
    tool_name: Identifier | None = None
    target_id: Identifier | None = None
    actor: Identifier | None = None
    risk: Risk | None = None
    approval_id: Identifier | None = None
    approval_status: Literal["pending", "approved", "rejected", "expired", "consumed"] | None = None
    policy_decision: Literal["ALLOW", "REQUIRE_APPROVAL", "DENY"] | None = None
    evidence_id: Identifier | None = None
    workflow_id: Identifier | None = None
    agent: Identifier | None = None
    template_id: Identifier | None = None
    template_version: int | None = None
    model_id: str | None = None
    disposition: str | None = None
    llm_attempt: int | None = None
    validation_status: str | None = None
    evidence_references: list[Identifier] = Field(default_factory=list)
    budget_consumption: dict[str, int | float] = Field(default_factory=dict)
    before_version: int | None = Field(default=None, ge=0)
    after_version: int | None = Field(default=None, ge=0)


class TargetState(Model):
    enabled: bool = True
    locked: bool = False
    identity_verified: bool = True
    reset_requested: bool = False
    reset_complete: bool = False
    auth_ok: bool = True
    vpn_connected: bool = True
    network_reachable: bool = True
    database_reachable: bool = True
    connection_ok: bool = True
    pool_healthy: bool = True
    pool_active: int = Field(default=0, ge=0)
    pool_capacity: int = Field(default=10, gt=0)
    service_running: bool = True
    service_healthy: bool = True
    disk_percent: float = Field(default=30, ge=0, le=100)
    eligible_temp_bytes: int = Field(default=0, ge=0)
    capacity_bytes: int = Field(default=100_000_000, gt=0)
    email_available: bool = True
    send_receive_ok: bool = True
    cpu_percent: float = Field(default=20, ge=0, le=100)

    @model_validator(mode="after")
    def capacity_invariants(self):
        if self.pool_active > self.pool_capacity:
            raise ValueError("Pool active connections exceed capacity")
        if self.eligible_temp_bytes > self.capacity_bytes * self.disk_percent / 100:
            raise ValueError("Eligible temporary bytes exceed occupied disk space")
        return self


class SimulatedTarget(Model):
    id: Identifier
    type: Category
    owner: Identifier
    criticality: Literal["routine", "critical"] = "routine"
    privileged: bool = False
    version: int = Field(default=0, ge=0)
    state: TargetState


class KnowledgeArticle(Model):
    article_id: Identifier
    version: int = Field(ge=1)
    title: Text
    category: Category
    symptoms: list[Text] = Field(min_length=1)
    common_causes: list[Text] = Field(min_length=1)
    diagnostic_procedures: list[Text] = Field(min_length=1)
    resolution_procedures: list[Text] = Field(min_length=1)
    preconditions: list[Text] = Field(min_length=1)
    risk: Risk
    verification_steps: list[Text] = Field(min_length=1)
    escalation_criteria: list[Text] = Field(min_length=1)


class VerificationEvidence(Model):
    id: Identifier
    incident_id: Identifier
    target_id: Identifier
    target_version: int = Field(ge=0)
    predicate_id: Identifier
    observed_at: datetime
    passed: bool


class ReconciliationStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    UNCERTAIN = "uncertain"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    CONFLICT = "conflict"


class IncidentMapping(Model):
    incident_id: Identifier
    instance_scope: str
    sys_id: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
    number: Identifier
    snapshot: dict[str, str]
    designated: bool = True


class RemoteUpdate(Model):
    operation_id: Identifier
    ticket_id: Identifier
    correlation_id: Identifier
    method: Literal["POST", "PATCH"]
    desired: dict[str, str]
    expected: dict[str, str] = Field(default_factory=dict)
    digest: str
    internal_priority: Priority | None = None
    verification_id: Identifier | None = None
    attempts: int = Field(default=0, ge=0)
    status: ReconciliationStatus = ReconciliationStatus.PENDING
    error: str | None = None
    instance_scope: str | None = None
    timestamp: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class EvaluationCase(Model):
    ticket_id: Identifier
    family: Identifier
    scenario: Identifier
    category: Category
    severity: Severity
    priority: Priority
    root_cause: Text
    expected_outcome: Literal["resolve", "escalate", "await_information", "approval"]
    permitted_actions: list[Identifier]
    expected_state: dict[str, bool | int | float]
    fault: Identifier | None = None
    lineage: Identifier | None = None


class FailureFixture(Model):
    stage: Literal["diagnostic", "remediation", "verification"]
    tool: Identifier
    code: Literal["SIMULATED_FAILURE", "OBSERVATION_UNAVAILABLE", "PREDICATE_FAILED"]
    partial_state: dict[str, bool | int | float] = Field(default_factory=dict)
    expected_invoked: bool = True
    effect: Literal["none", "partial", "verification_rejected"] = "none"


class ReplayFixture(Model):
    request_id: Identifier
    submissions: list[IncidentInput] = Field(min_length=2, max_length=2)
    conflicting_submission: IncidentInput

    @model_validator(mode="after")
    def replay_consistency(self):
        if self.submissions[0] != self.submissions[1] or self.conflicting_submission == self.submissions[0]:
            raise ValueError("Replay requires equal requests and one conflicting payload")
        return self


class ScenarioFixture(Model):
    ticket_id: Identifier
    target: SimulatedTarget
    lineage: Identifier
    diagnostic_evidence: list[Text] = Field(min_length=1)
    missing_information: list[Identifier] = Field(default_factory=list)
    approval_required: bool = False
    failure: FailureFixture | None = None
    replay: ReplayFixture | None = None
