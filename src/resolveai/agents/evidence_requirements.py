"""Versioned stage classification for observable incident evidence requirements."""
from enum import StrEnum
from typing import Literal

from resolveai.models.domain import Category, Model
from resolveai.tools.contracts import OBSERVATION_SCHEMAS
from resolveai.tools.registry import DIAGNOSTICS

VERSION = "evidence-requirements-v1"


class EvidenceStage(StrEnum):
    DIAGNOSTIC = "diagnostic"
    AUTHORISATION = "remediation_authorisation"
    VERIFICATION = "post_remediation_verification"
    OPTIONAL = "optional_investigation"
    UNKNOWN = "unknown_or_unmapped"


class EvidenceRequirement(Model):
    rule_version: Literal["evidence-requirements-v1"] = VERSION
    field: str
    stages: list[EvidenceStage]


class EvidenceConcern(Model):
    source: Literal["missing_information", "missing_evidence_fields", "optional_follow_up"]
    index: int
    requirement: EvidenceRequirement
    observed: bool
    blocking: bool
    reconciled: bool = False


D, A, V = EvidenceStage.DIAGNOSTIC, EvidenceStage.AUTHORISATION, EvidenceStage.VERIFICATION

# These fields are mapped against diagnostic contracts, existing policy preconditions,
# required_diagnostics and the action-linked verification predicates.
STAGES = {
    Category.PASSWORD_RESET: {
        "check_account_status.auth_ok": (D, A, V), "check_account_status.locked": (D, A),
        "check_account_status.enabled": (D, A), "check_account_status.privileged": (A,),
        "check_account_status.identity_verified": (A,), "check_account_status.reset_complete": (A, V),
        "reported_error_message": (D,),
    },
    Category.ACCOUNT_LOCKOUT: {
        "check_account_status.locked": (D, A, V), "check_account_status.auth_ok": (D, A, V),
        "check_account_status.enabled": (A,), "check_account_status.privileged": (A,),
        "check_account_status.identity_verified": (A,),
    },
    Category.VPN: {
        "check_vpn_status.connected": (D, A, V), "check_vpn_status.failure_reason": (D,),
        "check_network_connectivity.reachable": (A, V), "check_account_status.auth_ok": (A,),
        "check_account_status.enabled": (A,), "check_account_status.locked": (A,),
    },
    Category.DATABASE: {
        "inspect_connection_pool.active": (D, V), "inspect_connection_pool.capacity": (D,),
        "inspect_connection_pool.healthy": (D, A, V), "check_database_connectivity.reachable": (D, A, V),
        "check_database_connectivity.connection_ok": (D, V),
    },
    Category.APPLICATION: {
        "check_application_health.running": (D, V), "check_application_health.healthy": (D, A, V),
        "check_application_health.critical": (A,), "check_database_connectivity.reachable": (A,),
        "check_disk_utilisation.used_percent": (A,),
    },
    Category.DISK: {
        "check_disk_utilisation.used_percent": (D, A, V), "check_disk_utilisation.eligible_temp_bytes": (A,),
        "check_disk_utilisation.capacity_bytes": (A,),
    },
    Category.EMAIL: {
        "check_email_service_status.available": (D, A, V), "check_email_service_status.send_receive_ok": (D, V),
        "check_network_connectivity.reachable": (A, V),
    },
    Category.CPU: {
        "check_cpu_utilisation.cpu_percent": (D, A, V), "check_cpu_utilisation.simulated_cause": (A,),
        "check_application_health.running": (V,), "check_application_health.healthy": (V,),
        "check_application_health.critical": (A,), "check_database_connectivity.reachable": (A,),
        "check_disk_utilisation.used_percent": (A,),
    },
}


def requirements_for(category):
    if category not in STAGES:
        return []
    mapping = STAGES[category]
    fields = {f"{tool}.{field}" for tool, (categories, _) in DIAGNOSTICS.items() if category in categories
              for field in OBSERVATION_SCHEMAS[tool].model_fields} | set(mapping)
    return [EvidenceRequirement(field=field, stages=list(mapping.get(field, (EvidenceStage.OPTIONAL,))))
            for field in sorted(fields)]


def field_available(field, observations):
    if "." not in field:
        return False
    tool, name = field.split(".", 1)
    return any(item.tool_id == tool and item.observations.get(name) is not None for item in observations)


def classify_concerns(diagnosis, category, observations=(), *, reconciled_fields=()):
    """Only exact unambiguous field names may be deferred. Original text remains in Diagnosis."""
    requirements = requirements_for(category)
    by_name = {item.field: item for item in requirements}
    concerns = []
    for source in ("missing_information", "missing_evidence_fields", "optional_follow_up"):
        for index, text in enumerate(getattr(diagnosis, source)):
            name = text.strip().casefold().replace(" ", "_")
            matches = [item for item in requirements if item.field.split(".")[-1] == name]
            requirement = by_name.get(name) or (matches[0] if len(matches) == 1 else None)
            if requirement is None:
                requirement = EvidenceRequirement(field="unmapped", stages=[EvidenceStage.UNKNOWN])
            # Explicit optional prose remains optional only when it does not name a diagnostic prerequisite.
            blocking = D in requirement.stages or (
                EvidenceStage.UNKNOWN in requirement.stages and source != "optional_follow_up")
            # Only a literal qualified missing-information field can be reconciled against
            # a supported assessment of selected, validated observations. Preserve explicit
            # missing-evidence declarations, prose, and all downstream requirements.
            reconciled = (source == "missing_information" and text == requirement.field
                          and requirement.field in reconciled_fields)
            observed = reconciled or field_available(requirement.field, observations)
            concerns.append(EvidenceConcern(source=source, index=index, requirement=requirement,
                observed=observed, blocking=blocking and not reconciled, reconciled=reconciled))
    return concerns


def unresolved_authorisation(concerns, observations):
    return [concern for concern in concerns if A in concern.requirement.stages
            and not field_available(concern.requirement.field, observations)]
