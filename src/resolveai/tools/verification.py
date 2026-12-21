from datetime import timedelta
from time import perf_counter

from resolveai.models.domain import Category, VerificationEvidence, utc_now
from resolveai.storage.database import Database, Denied, NotFound
from resolveai.tools.contracts import (
    ActionLedgerEntry, DiagnosticResult, ErrorCode, ToolStatus, VerificationResult, VerificationSpec,
)
from resolveai.tools.executor import audit
from resolveai.tools.registry import required_diagnostics
from resolveai.tools.simulator import controls, load_incident, load_target


def load_action(connection, action_id):
    row = connection.execute("SELECT payload FROM action_ledger WHERE id=?", (action_id,)).fetchone()
    if not row:
        raise NotFound("Action unavailable")
    return ActionLedgerEntry.model_validate_json(row["payload"])


def verify_observations(connection, entry, target, evidence_ids):
    action, result = entry.action, entry.result
    if result.status != ToolStatus.OK or target.version != result.after_version:
        return False, ErrorCode.STALE_STATE
    if connection.execute("SELECT 1 FROM action_ledger WHERE ticket_id=? AND id<>? AND rowid > (SELECT rowid FROM action_ledger WHERE id=?)",
                          (action.ticket_id, action.action_id, action.action_id)).fetchone():
        return False, ErrorCode.STALE_STATE
    observed = {}
    for identifier in evidence_ids:
        row = connection.execute("SELECT payload FROM diagnostic_results WHERE id=?", (identifier,)).fetchone()
        if not row:
            return False, ErrorCode.INSUFFICIENT_EVIDENCE
        item = DiagnosticResult.model_validate_json(row["payload"])
        if (item.status != ToolStatus.OK or item.ticket_id != action.ticket_id or item.target_id != target.id
                or item.correlation_id != action.correlation_id or item.target_version != target.version
                or item.observed_at < result.finished_at
                or not utc_now()-timedelta(minutes=5) <= item.observed_at <= utc_now()):
            return False, ErrorCode.INSUFFICIENT_EVIDENCE
        observed[item.tool_id] = item.observations
    if not set(required_diagnostics(action.tool_id, target.type)) <= set(observed):
        return False, ErrorCode.INSUFFICIENT_EVIDENCE
    def field(tool, name):
        return observed.get(tool, {}).get(name)
    account = "check_account_status"
    if action.tool_id == "initiate_password_reset":
        passed = field(account, "reset_complete") is True and field(account, "auth_ok") is True
    elif action.tool_id == "unlock_eligible_account":
        passed = field(account, "locked") is False and field(account, "auth_ok") is True
    elif action.tool_id == "restore_vpn_connection":
        passed = field("check_vpn_status", "connected") is True and field("check_network_connectivity", "reachable") is True
    elif action.tool_id == "reset_database_pool":
        passed = (field("inspect_connection_pool", "healthy") is True and field("inspect_connection_pool", "active") == 0
                  and field("check_database_connectivity", "connection_ok") is True
                  and field("check_database_connectivity", "reachable") is True)
    elif action.tool_id == "restart_application_service":
        passed = field("check_application_health", "running") is True and field("check_application_health", "healthy") is True
        if target.type == Category.CPU:
            passed = passed and field("check_cpu_utilisation", "cpu_percent") < 80
    elif action.tool_id == "clean_temporary_files":
        passed = field("check_disk_utilisation", "used_percent") < 85
    elif action.tool_id == "restore_email_service":
        passed = field("check_email_service_status", "available") is True and field("check_email_service_status", "send_receive_ok") is True and field("check_network_connectivity", "reachable") is True
    else:
        passed = False
    private = controls(connection, target.id)
    if private.failure and private.failure.stage == "verification":
        passed = False
    return bool(passed), None if passed else ErrorCode.SIMULATED_FAILURE


class VerificationService:
    def __init__(self, db: Database):
        self.db = db
        db.initialize_tools()

    def verify(self, spec: VerificationSpec):
        spec = VerificationSpec.model_validate(spec.model_dump())
        start = perf_counter()
        with self.db.transaction() as connection:
            entry = load_action(connection, spec.action_id)
            action = entry.action
            incident = load_incident(connection, action.ticket_id)
            target = load_target(connection, incident, action.target_id)
            passed, error = verify_observations(connection, entry, target, spec.evidence_ids)
            result = VerificationResult(action_id=action.action_id, ticket_id=incident.id, target_id=target.id,
                target_version=target.version, correlation_id=action.correlation_id,
                predicate_id=f"{action.tool_id}-v1", evidence_ids=spec.evidence_ids,
                passed=passed, status=ToolStatus.OK if passed else ToolStatus.FAILED, error=error,
                duration_ms=int((perf_counter()-start)*1000))
            evidence = VerificationEvidence(id=result.id, incident_id=incident.id, target_id=target.id,
                target_version=target.version, predicate_id=result.predicate_id, observed_at=result.observed_at, passed=passed)
            connection.execute("INSERT INTO verification_evidence VALUES(?,?,?,?)",
                               (evidence.id, incident.id, target.id, evidence.model_dump_json()))
            connection.execute("INSERT INTO trusted_verifications VALUES(?,?,?)",
                               (result.id, action.action_id, result.model_dump_json()))
            audit(connection, incident.id, action.correlation_id, "verification_result", "success" if passed else "failed",
                  action=action.action_id, target=target.id, tool=action.tool_id, error=error, started=start,
                  evidence=result.id)
            return result


def verify_resolution(connection, incident, verification_id):
    row = connection.execute("SELECT payload FROM trusted_verifications WHERE id=?", (verification_id,)).fetchone()
    if not row:
        raise Denied("Trusted action verification unavailable")
    result = VerificationResult.model_validate_json(row["payload"])
    entry = load_action(connection, result.action_id)
    target = load_target(connection, incident, result.target_id)
    if (not result.passed or result.ticket_id != incident.id or entry.action.ticket_id != incident.id
            or incident.category != target.type
            or result.target_version != target.version or result.predicate_id != f"{entry.action.tool_id}-v1"
            or not utc_now()-timedelta(minutes=5) <= result.observed_at <= utc_now()):
        raise Denied("Verification invalid or stale")
    passed, _ = verify_observations(connection, entry, target, result.evidence_ids)
    if not passed:
        raise Denied("Postconditions no longer verified")
