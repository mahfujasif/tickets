from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import Field, JsonValue, StrictBool, model_validator

from resolveai.models.domain import Category, Identifier, Model, Risk, new_id, utc_now


class ToolStatus(StrEnum):
    OK = "OK"
    FAILED = "FAILED"
    DENIED = "DENIED"
    ALREADY_APPLIED = "ALREADY_APPLIED"


class Decision(StrEnum):
    ALLOW = "ALLOW"
    REQUIRE_APPROVAL = "REQUIRE_APPROVAL"
    DENY = "DENY"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CONSUMED = "consumed"


class ErrorCode(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    NOT_FOUND = "NOT_FOUND"
    STALE_STATE = "STALE_STATE"
    DENIED = "DENIED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    SIMULATED_FAILURE = "SIMULATED_FAILURE"
    STORAGE_ERROR = "STORAGE_ERROR"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    CONFLICT = "CONFLICT"


class EmptyParameters(Model):
    pass


MAX_CLEANUP_BYTES = 1_000_000_000


class CleanupParameters(Model):
    max_bytes: Annotated[int, Field(strict=True, gt=0, le=MAX_CLEANUP_BYTES)]


class AccountObservation(Model):
    locked: StrictBool
    enabled: StrictBool | None = None
    privileged: StrictBool | None = None
    identity_verified: StrictBool | None = None
    reset_complete: StrictBool | None = None
    auth_ok: StrictBool


class VpnObservation(Model):
    connected: StrictBool
    failure_reason: Literal["none", "network_unreachable", "authentication", "tunnel_down"]


class NetworkObservation(Model):
    reachable: StrictBool
    latency_ms: Annotated[int, Field(strict=True, ge=0)] | None


class DatabaseObservation(Model):
    reachable: StrictBool
    connection_ok: StrictBool


class PoolObservation(Model):
    active: Annotated[int, Field(strict=True, ge=0)]
    capacity: Annotated[int, Field(strict=True, gt=0)]
    healthy: StrictBool

    @model_validator(mode="after")
    def within_capacity(self):
        if self.active > self.capacity:
            raise ValueError("Pool observation exceeds capacity")
        return self


class ApplicationObservation(Model):
    running: StrictBool
    healthy: StrictBool
    critical: StrictBool


class DiskObservation(Model):
    used_percent: float = Field(ge=0, le=100)
    eligible_temp_bytes: Annotated[int, Field(strict=True, ge=0)]
    capacity_bytes: Annotated[int, Field(strict=True, gt=0)]

    @model_validator(mode="after")
    def within_capacity(self):
        if self.eligible_temp_bytes > self.capacity_bytes * self.used_percent / 100:
            raise ValueError("Invalid disk observation")
        return self


class EmailObservation(Model):
    available: StrictBool
    send_receive_ok: StrictBool


class CpuObservation(Model):
    cpu_percent: float = Field(ge=0, le=100)
    simulated_cause: Literal["service"] | None


OBSERVATION_SCHEMAS = {
    "check_account_status": AccountObservation, "check_vpn_status": VpnObservation,
    "check_network_connectivity": NetworkObservation, "check_database_connectivity": DatabaseObservation,
    "inspect_connection_pool": PoolObservation, "check_application_health": ApplicationObservation,
    "check_disk_utilisation": DiskObservation, "check_email_service_status": EmailObservation,
    "check_cpu_utilisation": CpuObservation,
}


class ToolDefinition(Model):
    id: Identifier
    description: str
    target_types: frozenset[Category]
    mutating: bool
    risk: Risk
    parameter_schema: dict
    observation_schema: dict | None = None


class ToolInvocation(Model):
    invocation_id: Identifier = Field(default_factory=new_id)
    ticket_id: Identifier
    target_id: Identifier
    correlation_id: Identifier
    tool_id: Identifier
    expected_state_version: Annotated[int, Field(strict=True, ge=0)]
    parameters: dict[str, JsonValue] = Field(default_factory=dict)


class DiagnosticRequest(ToolInvocation):
    pass


class DiagnosticResult(Model):
    result_id: Identifier = Field(default_factory=new_id)
    invocation_id: Identifier
    ticket_id: Identifier
    target_id: Identifier
    correlation_id: Identifier
    tool_id: Identifier
    target_version: int | None = None
    status: ToolStatus
    observations: dict[str, bool | int | float | str | None] = Field(default_factory=dict)
    started_at: datetime
    observed_at: datetime = Field(default_factory=utc_now)
    duration_ms: int = Field(ge=0)
    error: ErrorCode | None = None

    @model_validator(mode="after")
    def valid_observations(self):
        if self.status == ToolStatus.OK:
            if self.tool_id not in OBSERVATION_SCHEMAS or self.error is not None or self.target_version is None:
                raise ValueError("Invalid successful diagnostic")
            OBSERVATION_SCHEMAS[self.tool_id].model_validate(self.observations)
        elif self.observations or self.error is None:
            raise ValueError("Failed diagnostic cannot expose observations")
        return self


class ProposedAction(ToolInvocation):
    action_id: Identifier
    plan_step_id: Identifier
    plan_version: int = Field(default=1, ge=1)
    evidence_ids: list[Identifier] = Field(min_length=0, max_length=12)
    proposed_risk: Risk = Risk.MEDIUM


class PolicyDecision(Model):
    decision: Decision
    reason: str
    risk: Risk
    digest: str
    policy_version: Literal["1"] = "1"


class ApprovalRequest(Model):
    id: Identifier = Field(default_factory=new_id)
    ticket_id: Identifier
    action_id: Identifier
    target_id: Identifier
    correlation_id: Identifier
    tool_id: Identifier
    parameters: dict
    target_version: int
    requester: Identifier
    digest: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    requested_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    approver: Identifier | None = None
    decided_at: datetime | None = None
    action: ProposedAction


class ApprovalDecision(Model):
    approval_id: Identifier
    approve: bool = Field(strict=True)


class RemediationResult(Model):
    action_id: Identifier
    invocation_id: Identifier
    ticket_id: Identifier
    target_id: Identifier
    correlation_id: Identifier
    tool_id: Identifier
    status: ToolStatus
    before_version: int | None = None
    after_version: int | None = None
    changed_fields: list[str] = Field(default_factory=list)
    risk: Risk = Risk.PROHIBITED
    approval_id: Identifier | None = None
    started_at: datetime
    finished_at: datetime = Field(default_factory=utc_now)
    duration_ms: int = Field(ge=0)
    error: ErrorCode | None = None
    audit_id: Identifier | None = None


class ActionLedgerEntry(Model):
    action: ProposedAction
    digest: str
    actor: Identifier
    result: RemediationResult


class VerificationSpec(Model):
    action_id: Identifier
    evidence_ids: list[Identifier] = Field(max_length=12)


class VerificationResult(Model):
    id: Identifier = Field(default_factory=new_id)
    action_id: Identifier
    ticket_id: Identifier
    target_id: Identifier
    target_version: int
    correlation_id: Identifier
    predicate_id: Identifier
    evidence_ids: list[Identifier]
    passed: bool
    status: ToolStatus
    observed_at: datetime = Field(default_factory=utc_now)
    duration_ms: int = Field(default=0, ge=0)
    error: ErrorCode | None = None
