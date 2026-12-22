"""Versioned, observable-only assessment for Phase 05 diagnostic reasoning."""
from datetime import datetime, timedelta
from enum import StrEnum
from collections.abc import Sequence
from typing import Literal
import re

from pydantic import Field, ValidationError

from resolveai.models.domain import Category, Model, utc_now
from resolveai.tools.contracts import DiagnosticResult, ToolStatus, OBSERVATION_SCHEMAS
from resolveai.tools.registry import ToolRegistry
from resolveai.agents.evidence_requirements import EvidenceRequirement, requirements_for, classify_concerns

RULE_VERSION = "diagnostic-evidence-v1"


class EvidenceStatus(StrEnum):
    CONFIRMED = "confirmed"
    PROBABLE = "supported_probable"
    INSUFFICIENT = "insufficient"
    CONTRADICTORY = "contradictory"
    INVALID = "stale_or_invalid"
    UNSUPPORTED = "unsupported"


class Hypothesis(StrEnum):
    CREDENTIAL_EXPIRY = "credential_expiry"
    ACCOUNT_LOCKOUT = "account_lockout"
    VPN_DISCONNECTED = "vpn_disconnected"
    DATABASE_CONNECTIVITY = "database_connectivity_failure"
    POOL_SATURATION = "database_pool_problem"
    APPLICATION_UNAVAILABLE = "application_unavailable"
    DISK_EXHAUSTION = "disk_exhaustion"
    EMAIL_UNAVAILABLE = "email_unavailable"
    CPU_SATURATION = "cpu_saturation"
    UNKNOWN = "unknown"


class Agreement(StrEnum):
    AGREES = "agrees"
    DISAGREES = "disagrees"
    MODEL_CONCERN = "model_concern"
    DOWNSTREAM_CONCERN = "downstream_concern"
    OBJECTIVE_INSUFFICIENT = "objective_insufficient"
    UNASSESSED = "unassessed_model_hypothesis"


class EvidenceAssessment(Model):
    rule_version: Literal["diagnostic-evidence-v1"] = RULE_VERSION
    category: Category
    status: EvidenceStatus
    finding_scope: Literal["technical_condition", "probable_cause", "unresolved"] = "unresolved"
    root_cause_confirmed: Literal[False] = False
    reason_codes: list[str]
    required_evidence: list[str]
    observed_evidence_ids: list[str] = Field(default_factory=list)
    observed_fields: list[str] = Field(default_factory=list)
    missing_mandatory_fields: list[str] = Field(default_factory=list)
    supported_hypotheses: list[Hypothesis] = Field(default_factory=list)
    stage_requirements: list[EvidenceRequirement] = Field(default_factory=list)


SUPPORTING_TOOL = {
    Hypothesis.CREDENTIAL_EXPIRY: "check_account_status", Hypothesis.ACCOUNT_LOCKOUT: "check_account_status",
    Hypothesis.VPN_DISCONNECTED: "check_vpn_status", Hypothesis.DATABASE_CONNECTIVITY: "check_database_connectivity",
    Hypothesis.POOL_SATURATION: "inspect_connection_pool", Hypothesis.APPLICATION_UNAVAILABLE: "check_application_health",
    Hypothesis.DISK_EXHAUSTION: "check_disk_utilisation", Hypothesis.EMAIL_UNAVAILABLE: "check_email_service_status",
    Hypothesis.CPU_SATURATION: "check_cpu_utilisation",
}

REQUIRED = {
    Category.PASSWORD_RESET: ("check_account_status.auth_ok", "check_account_status.locked", "check_account_status.enabled", "reported_error_message"),
    Category.ACCOUNT_LOCKOUT: ("check_account_status.locked", "check_account_status.auth_ok"),
    Category.VPN: ("check_vpn_status.connected", "check_vpn_status.failure_reason"),
    Category.DATABASE: ("inspect_connection_pool OR check_database_connectivity",),
    Category.APPLICATION: ("check_application_health.running", "check_application_health.healthy"),
    Category.DISK: ("check_disk_utilisation.used_percent",),
    Category.EMAIL: ("check_email_service_status.available", "check_email_service_status.send_receive_ok"),
    Category.CPU: ("check_cpu_utilisation.cpu_percent",),
}


def assess_evidence(category: Category, observations: Sequence[DiagnosticResult], *,
                    scope: tuple[str, str, str, int], reported_text: str = "", now: datetime | None = None) -> EvidenceAssessment:
    """Assess scoped read-only observations; reported text is corroboration only."""
    now = now or utc_now()
    required = list(REQUIRED.get(category, ()))
    seen, by_tool, refs, fields = {}, {}, [], []

    def result(status, reason, *, missing=(), hypotheses=()):
        return EvidenceAssessment(category=category, status=status, finding_scope="technical_condition" if status == EvidenceStatus.CONFIRMED else "probable_cause" if status == EvidenceStatus.PROBABLE else "unresolved",
            reason_codes=[reason], required_evidence=required,
            observed_evidence_ids=refs, observed_fields=sorted(set(fields)), missing_mandatory_fields=list(missing),
            supported_hypotheses=list(hypotheses), stage_requirements=requirements_for(category))

    if category not in REQUIRED:
        return result(EvidenceStatus.UNSUPPORTED, "unsupported_category")
    for item in observations:
        if not isinstance(item, DiagnosticResult):
            return result(EvidenceStatus.INVALID, "invalid_observation_contract")
        try:
            item = DiagnosticResult.model_validate(item.model_dump())
            definition = ToolRegistry().lookup(item.tool_id)
        except ValidationError as exc:
            model = OBSERVATION_SCHEMAS.get(item.tool_id)
            allowed = set(model.model_fields) if model is not None else set()
            missing = sorted({f"{item.tool_id}.{error['loc'][-1]}" for error in exc.errors(include_input=False)
                              if error["type"] == "missing" and error["loc"] and error["loc"][-1] in allowed})
            return result(EvidenceStatus.INVALID, "invalid_observation_contract", missing=missing)
        except (ValueError, RuntimeError):
            return result(EvidenceStatus.INVALID, "invalid_observation_contract")
        if (definition.mutating or category not in definition.target_types or item.status != ToolStatus.OK
                or (item.ticket_id, item.target_id, item.correlation_id, item.target_version) != scope
                or not now-timedelta(minutes=5) <= item.observed_at <= now):
            return result(EvidenceStatus.INVALID, "invalid_scope_status_or_freshness")
        if item.result_id in seen:
            if seen[item.result_id].model_dump_json() != item.model_dump_json():
                return result(EvidenceStatus.INVALID, "conflicting_observation_identity")
            continue
        previous = by_tool.get(item.tool_id)
        if previous is not None and previous != item.observations:
            return result(EvidenceStatus.CONTRADICTORY, "conflicting_tool_observations")
        seen[item.result_id] = item
        by_tool[item.tool_id] = item.observations
        refs.append(item.result_id)
        fields.extend(f"{item.tool_id}.{field}" for field, value in item.observations.items() if value is not None)

    def confirmed(reason, code):
        return result(EvidenceStatus.CONFIRMED, reason, hypotheses=[code])

    def contradicted(reason="condition_not_observed"):
        return result(EvidenceStatus.CONTRADICTORY, reason)

    if category == Category.DATABASE:
        pool, db = by_tool.get("inspect_connection_pool"), by_tool.get("check_database_connectivity")
        if pool and (not pool["healthy"] or pool["active"] == pool["capacity"]):
            hypotheses = [Hypothesis.POOL_SATURATION]
            if db and (not db["reachable"] or not db["connection_ok"]):
                hypotheses.append(Hypothesis.DATABASE_CONNECTIVITY)
            return result(EvidenceStatus.CONFIRMED, "database_pool_abnormal", hypotheses=hypotheses)
        if db and (not db["reachable"] or not db["connection_ok"]):
            return confirmed("database_connectivity_abnormal", Hypothesis.DATABASE_CONNECTIVITY)
        if pool and db:
            return contradicted()
        return result(EvidenceStatus.INSUFFICIENT, "database_observation_missing", missing=["inspect_connection_pool" if not pool else "check_database_connectivity"])

    tool = required[0].split(".")[0]
    values = by_tool.get(tool)
    if values is None:
        return result(EvidenceStatus.INSUFFICIENT, "required_tool_missing", missing=required)
    if category == Category.PASSWORD_RESET:
        if values.get("enabled") is None:
            return result(EvidenceStatus.INSUFFICIENT, "account_enabled_unknown", missing=["check_account_status.enabled"])
        if values["auth_ok"] or values["locked"] or not values["enabled"]:
            return contradicted("password_failure_not_supported")
        clauses = re.split(r"[.!?]", reported_text)
        explicit_expiry = any(re.search(r"\bpassword\s+(?:(?:has|is|had|was)\s+)?expired\b|\bexpired[- ]password\b", clause, re.I)
            and not re.search(r"\b(?:no|not|unknown|unconfirmed|unclear|unsure|without|denies)\b", clause, re.I) for clause in clauses)
        if explicit_expiry:
            return result(EvidenceStatus.PROBABLE, "reported_expiry_and_auth_failure", hypotheses=[Hypothesis.CREDENTIAL_EXPIRY])
        return result(EvidenceStatus.INSUFFICIENT, "auth_failure_cause_unconfirmed", missing=["reported_error_message"])
    if category == Category.ACCOUNT_LOCKOUT:
        return confirmed("account_locked_and_auth_failed", Hypothesis.ACCOUNT_LOCKOUT) if values["locked"] and not values["auth_ok"] else contradicted()
    if category == Category.VPN:
        if values["connected"] or values["failure_reason"] == "none":
            return contradicted("vpn_state_inconsistent_or_connected")
        return confirmed("vpn_disconnected", Hypothesis.VPN_DISCONNECTED)
    if category == Category.APPLICATION:
        if values["healthy"] and not values["running"]:
            return contradicted("application_health_inconsistent")
        return confirmed("application_unhealthy", Hypothesis.APPLICATION_UNAVAILABLE) if not values["healthy"] else contradicted()
    if category == Category.DISK:
        return confirmed("disk_threshold_reached", Hypothesis.DISK_EXHAUSTION) if values["used_percent"] >= 85 else contradicted()
    if category == Category.EMAIL:
        if not values["available"] and values["send_receive_ok"]:
            return contradicted("email_state_inconsistent")
        return confirmed("email_unavailable", Hypothesis.EMAIL_UNAVAILABLE) if not values["available"] or not values["send_receive_ok"] else contradicted()
    return confirmed("cpu_threshold_reached", Hypothesis.CPU_SATURATION) if values["cpu_percent"] >= 80 else contradicted()


def assessed_concerns(assessment, diagnosis, observations=()):
    # The assessment is calculated from selected scoped observations by the application.
    # An explicit matching hypothesis and objective support are required before
    # resolving a literal missing-information field against already-observed evidence.
    reconciled_fields = ()
    if (assessment.status in (EvidenceStatus.CONFIRMED, EvidenceStatus.PROBABLE)
            and diagnosis.hypothesis_code in assessment.supported_hypotheses
            and not diagnosis.contradictory and not assessment.missing_mandatory_fields):
        reconciled_fields = assessment.observed_fields
    return classify_concerns(diagnosis, assessment.category, observations, reconciled_fields=reconciled_fields)


def model_agreement(assessment, diagnosis):
    concerns = assessed_concerns(assessment, diagnosis)
    if diagnosis.contradictory or any(item.blocking for item in concerns):
        return Agreement.MODEL_CONCERN
    if assessment.status not in (EvidenceStatus.CONFIRMED, EvidenceStatus.PROBABLE):
        return Agreement.OBJECTIVE_INSUFFICIENT
    if diagnosis.hypothesis_code is None:
        return Agreement.UNASSESSED
    if diagnosis.hypothesis_code not in assessment.supported_hypotheses:
        return Agreement.DISAGREES
    if any(item.source != "optional_follow_up" for item in concerns):
        return Agreement.DOWNSTREAM_CONCERN
    return Agreement.AGREES


def safe_missing_fields(diagnosis, assessment):
    """Expose only recognised field names and counts; free text stays masked."""
    allowed = set(assessment.required_evidence + assessment.observed_fields + assessment.missing_mandatory_fields)
    allowed.update(field.split(".")[-1] for field in tuple(allowed))
    allowed.update(item.field for item in assessment.stage_requirements)
    allowed.update(item.field.split(".")[-1] for item in assessment.stage_requirements)
    allowed.add("other")
    items = diagnosis.missing_evidence_fields + diagnosis.missing_information
    return {"fields": sorted({item for item in items if item in allowed}),
            "unmapped_count": sum(item not in allowed for item in items)}
