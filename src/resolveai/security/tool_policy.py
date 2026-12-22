import hashlib
import json
from datetime import timedelta

from resolveai.models.domain import Category, Priority, Risk, Severity, Status, utc_now
from resolveai.storage.database import Denied, NotFound
from resolveai.tools.contracts import ApprovalStatus, Decision, DiagnosticResult, PolicyDecision, ToolStatus
from resolveai.tools.registry import REMEDIATIONS, ToolRegistry, required_diagnostics
from resolveai.tools.simulator import controls, load_incident, load_target

POLICY_VERSION = "1"


def action_digest(action, actor):
    fields = action.model_dump(mode="json", exclude={"invocation_id", "proposed_risk"})
    fields["evidence_ids"] = sorted(fields["evidence_ids"])
    return hashlib.sha256(json.dumps({"action": fields, "actor": actor, "policy": POLICY_VERSION},
                                    sort_keys=True).encode()).hexdigest()


def current_diagnostics(connection, action, target):
    if len(action.evidence_ids) != len(set(action.evidence_ids)):
        raise Denied("Noncanonical diagnostic references")
    found = {}
    for identifier in action.evidence_ids:
        row = connection.execute("SELECT payload FROM diagnostic_results WHERE id=?", (identifier,)).fetchone()
        if not row:
            raise Denied("Missing trusted diagnostic")
        result = DiagnosticResult.model_validate_json(row["payload"])
        if (result.status != ToolStatus.OK or result.ticket_id != action.ticket_id or result.target_id != target.id
                or result.target_version != target.version or result.correlation_id != action.correlation_id
                or not utc_now()-timedelta(minutes=5) <= result.observed_at <= utc_now()):
            raise Denied("Invalid or stale diagnostic")
        if result.tool_id in found and found[result.tool_id].observations != result.observations:
            raise Denied("Conflicting trusted diagnostics")
        found[result.tool_id] = result
    return found


def preconditions(tool, target, private, parameters):
    state = target.state
    account = state.enabled and state.identity_verified and not target.privileged and not private.suspicious
    return {
        "initiate_password_reset": account and not state.auth_ok and not state.locked and not state.reset_requested and not state.reset_complete,
        "unlock_eligible_account": account and state.locked and not state.auth_ok,
        "restore_vpn_connection": not state.vpn_connected and state.network_reachable and state.auth_ok and state.enabled and not state.locked,
        "reset_database_pool": not state.pool_healthy and state.database_reachable,
        "restart_application_service": state.database_reachable and state.disk_percent < 100
            and ((target.type == Category.CPU and private.cpu_service_caused and state.cpu_percent >= 80)
                 or (target.type != Category.CPU and not state.service_healthy)),
        "clean_temporary_files": state.disk_percent >= 85 and state.eligible_temp_bytes > 0
            and 0 < parameters.get("max_bytes", 0) <= state.eligible_temp_bytes
            and state.disk_percent - 100*state.eligible_temp_bytes/state.capacity_bytes < 85,
        "restore_email_service": not state.email_available and state.network_reachable,
    }[tool]


def evaluate_policy(connection, action, actor, approval=None):
    digest = action_digest(action, actor)
    def decision(value, reason, risk=Risk.PROHIBITED):
        return PolicyDecision(decision=value, reason=reason, risk=risk, digest=digest)
    try:
        registry = ToolRegistry()
        definition = registry.lookup(action.tool_id)
        if not definition.mutating:
            return decision(Decision.DENY, "NOT_REMEDIATION")
        parameters = registry.validate_parameters(action.tool_id, action.parameters)
        incident = load_incident(connection, action.ticket_id)
        target = load_target(connection, incident, action.target_id)
        private = controls(connection, target.id)
        if (actor != "SYN-analyst" or incident.status not in {Status.IN_PROGRESS, Status.AWAITING_APPROVAL}
                or incident.category != target.type or incident.severity is None or incident.priority is None
                or target.type not in definition.target_types or private.missing_information
                or target.version != action.expected_state_version):
            return decision(Decision.DENY, "INELIGIBLE_CONTEXT")
        if action.tool_id in ("initiate_password_reset", "unlock_eligible_account") and (target.privileged or private.suspicious):
            return decision(Decision.DENY, "PROHIBITED_ACCOUNT")
        if not preconditions(action.tool_id, target, private, parameters):
            return decision(Decision.DENY, "PRECONDITION_FAILED")
        found = current_diagnostics(connection, action, target)
        if not set(required_diagnostics(action.tool_id, target.type)) <= set(found):
            return decision(Decision.DENY, "INSUFFICIENT_DIAGNOSTIC_EVIDENCE")
        if action.tool_id in ("initiate_password_reset", "unlock_eligible_account"):
            account = found["check_account_status"].observations
            if (account.get("privileged") is not False or account.get("enabled") is not True
                    or account.get("identity_verified") is not True
                    or (action.tool_id == "initiate_password_reset" and account.get("reset_complete") is not False)):
                return decision(Decision.DENY, "INSUFFICIENT_AUTHORISATION_EVIDENCE")
        risk = Risk.HIGH if (target.criticality == "critical" or private.shared or
                            incident.severity in (Severity.S1, Severity.S2) or incident.priority in (Priority.P1, Priority.P2)) else definition.risk
        if approval is not None and (
                approval.digest != digest or approval.requester != actor or approval.target_version != target.version
                or approval.status in (ApprovalStatus.CONSUMED, ApprovalStatus.REJECTED, ApprovalStatus.EXPIRED)
                or approval.expires_at <= utc_now()):
            return decision(Decision.DENY, "INVALID_APPROVAL", risk)
        if risk == Risk.HIGH:
            if (approval is None or approval.status != ApprovalStatus.APPROVED or approval.digest != digest
                    or approval.requester != actor or approval.approver != "SYN-approver"
                    or approval.expires_at <= utc_now() or approval.target_version != target.version):
                return decision(Decision.REQUIRE_APPROVAL, "APPROVAL_REQUIRED", risk)
        if incident.status == Status.AWAITING_APPROVAL and risk != Risk.HIGH:
            return decision(Decision.DENY, "INCIDENT_WAITING_FOR_APPROVAL")
        return decision(Decision.ALLOW, "ELIGIBLE", risk)
    except (Denied, ValueError, LookupError):
        return decision(Decision.DENY, "INVALID_SCOPE_OR_EVIDENCE")
    except NotFound:
        return decision(Decision.DENY, "TARGET_UNAVAILABLE")
