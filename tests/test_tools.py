from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from pydantic import ValidationError

from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import (
    Category, FailureFixture, IncidentInput, IncidentPatch, Priority, Risk, Severity,
    SimulatedTarget, Status, TargetState, VerificationEvidence, new_id, utc_now,
)
from resolveai.storage.database import Database, Denied
from resolveai.tools.contracts import (
    ApprovalDecision, ApprovalStatus, Decision, DiagnosticRequest, ErrorCode,
    ProposedAction, ToolStatus, VerificationSpec,
)
from resolveai.tools.executor import ToolExecutor, load_approval, save_approval
from resolveai.tools.registry import DIAGNOSTICS, REMEDIATIONS, required_diagnostics
from resolveai.tools.simulator import SimulatorAdmin, SimulatorControls
from resolveai.tools.verification import VerificationService


CASES = [
    (Category.PASSWORD_RESET, "initiate_password_reset", {"auth_ok": False}, {}, {"reset_complete": True, "auth_ok": True}),
    (Category.ACCOUNT_LOCKOUT, "unlock_eligible_account", {"locked": True, "auth_ok": False}, {}, {"locked": False, "auth_ok": True}),
    (Category.VPN, "restore_vpn_connection", {"vpn_connected": False}, {}, {"vpn_connected": True}),
    (Category.DATABASE, "reset_database_pool", {"pool_healthy": False, "connection_ok": False, "pool_active": 10}, {}, {"pool_healthy": True, "pool_active": 0, "connection_ok": True}),
    (Category.APPLICATION, "restart_application_service", {"service_running": False, "service_healthy": False}, {}, {"service_healthy": True, "service_running": True}),
    (Category.DISK, "clean_temporary_files", {"disk_percent": 96, "eligible_temp_bytes": 25000000}, {"max_bytes": 25000000}, {"eligible_temp_bytes": 0, "disk_percent": 71}),
    (Category.EMAIL, "restore_email_service", {"email_available": False, "send_receive_ok": False}, {}, {"email_available": True, "send_receive_ok": True}),
]


def setup(tmp_path, category, state, *, critical=False, privileged=False, private=None, settings=None):
    db = Database(tmp_path / "tools.sqlite3")
    adapter = SQLiteIncidentAdapter(db)
    ticket = adapter.create_incident(IncidentInput(title="Synthetic incident", description="Synthetic symptom",
        caller="SYN-user", target_id="SYN-target"), new_id())
    ticket = adapter.update_incident(ticket.id, IncidentPatch(category=category,
        severity=Severity.S1 if critical else Severity.S3, priority=Priority.P1 if critical else Priority.P3), ticket.version)
    ticket = adapter.transition(ticket.id, Status.IN_PROGRESS, ticket.version)
    target = SimulatedTarget(id=ticket.target_id, owner=ticket.caller, type=category,
        criticality="critical" if critical else "routine", privileged=privileged, state=TargetState(**state))
    admin = SimulatorAdmin(db)
    admin.initialize(ticket.id, target, private)
    executor = ToolExecutor(db, settings)
    correlation = executor.begin_run(ticket.id)
    return db, adapter, ticket, target, executor, correlation


def diagnostics(executor, ticket, target, correlation, action_tool, version=0):
    return [executor.diagnose(DiagnosticRequest(ticket_id=ticket.id, target_id=target.id,
        correlation_id=correlation, tool_id=tool, expected_state_version=version))
        for tool in required_diagnostics(action_tool, target.type)]


def proposal(ticket, target, correlation, tool, evidence, params=None, version=0):
    return ProposedAction(action_id=new_id(), plan_step_id=new_id(), ticket_id=ticket.id, target_id=target.id,
        correlation_id=correlation, tool_id=tool, expected_state_version=version,
        evidence_ids=[item.result_id for item in evidence], parameters=params or {})


def snapshot(db, target):
    with db.transaction() as connection:
        return SimulatedTarget.model_validate_json(connection.execute("SELECT payload FROM simulated_targets WHERE id=?", (target.id,)).fetchone()[0])


@pytest.mark.parametrize("tool", list(DIAGNOSTICS))
def test_all_diagnostics_read_only(tmp_path, tool):
    category = sorted(DIAGNOSTICS[tool][0], key=str)[0]
    db, _, ticket, target, executor, correlation = setup(tmp_path, category, {})
    result = executor.dispatch(DiagnosticRequest(ticket_id=ticket.id, target_id=target.id,
        correlation_id=correlation, tool_id=tool, expected_state_version=0))
    assert result.status == ToolStatus.OK and result.observations
    assert result.target_version == 0 and snapshot(db, target) == target
    assert "state" not in result.observations and "failure" not in result.observations
    assert len(executor.registry.list_tools()) == 16


@pytest.mark.parametrize("category,tool,state,params,expected", CASES)
def test_all_remediations_and_verification(tmp_path, category, tool, state, params, expected):
    db, adapter, ticket, target, executor, correlation = setup(tmp_path, category, state)
    evidence = diagnostics(executor, ticket, target, correlation, tool)
    action = proposal(ticket, target, correlation, tool, evidence, params)
    assert executor.policy(action).decision == Decision.ALLOW
    result = executor.execute(action)
    assert result.status == ToolStatus.OK and result.before_version == 0 and result.after_version == 1
    updated = snapshot(db, target)
    for key, value in expected.items():
        assert getattr(updated.state, key) == value
    assert executor.execute(action).status == ToolStatus.ALREADY_APPLIED
    assert snapshot(db, target).version == 1
    with pytest.raises(Denied):
        adapter.resolve_incident(ticket.id, "fabricated", ticket.version)
    after = diagnostics(executor, ticket, target, correlation, tool, 1)
    verified = VerificationService(db).verify(VerificationSpec(action_id=action.action_id, evidence_ids=[item.result_id for item in after]))
    assert verified.passed
    resolved = adapter.resolve_incident(ticket.id, verified.id, ticket.version)
    closed = adapter.close_incident(ticket.id, verified.id, resolved.version)
    assert closed.status == Status.CLOSED
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM action_ledger").fetchone()[0] == 1


@pytest.mark.parametrize("kind", ["wrong_type", "wrong_target", "invalid_params", "unknown_tool", "stale", "wrong_ticket", "mutating"])
def test_diagnostic_rejection(tmp_path, kind):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {})
    fields = dict(ticket_id=ticket.id, target_id=target.id, correlation_id=correlation,
                  tool_id="check_vpn_status", expected_state_version=0)
    changes = {"wrong_type": {"tool_id": "check_disk_utilisation"}, "wrong_target": {"target_id": "unrelated"},
               "invalid_params": {"parameters": {"command": "synthetic forbidden"}}, "unknown_tool": {"tool_id": "execute_shell"},
               "stale": {"expected_state_version": 1}, "wrong_ticket": {"ticket_id": "other"},
               "mutating": {"tool_id": "restore_vpn_connection"}}
    result = executor.diagnose(DiagnosticRequest(**{**fields, **changes[kind]}))
    assert result.status != ToolStatus.OK and not result.observations
    assert snapshot(db, target) == target


def test_missing_target_and_injected_diagnostic_failure(tmp_path):
    private = SimulatorControls(failure=FailureFixture(stage="diagnostic", tool="check_vpn_status", code="OBSERVATION_UNAVAILABLE"))
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False}, private=private)
    request = DiagnosticRequest(ticket_id=ticket.id, target_id=target.id, correlation_id=correlation,
                                tool_id="check_vpn_status", expected_state_version=0)
    result = executor.diagnose(request)
    assert result.error == ErrorCode.SIMULATED_FAILURE and result.observations == {}
    with db.transaction() as connection:
        connection.execute("DELETE FROM diagnostic_results")
        connection.execute("DELETE FROM simulation_controls")
        connection.execute("DELETE FROM simulated_targets")
    assert executor.diagnose(request).error == ErrorCode.NOT_FOUND


@pytest.mark.parametrize("private,privileged", [(SimulatorControls(suspicious=True), False), (SimulatorControls(), True),
                                                (SimulatorControls(missing_information=True), False)])
def test_prohibited_or_missing_information(tmp_path, private, privileged):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.ACCOUNT_LOCKOUT,
        {"locked": True, "auth_ok": False}, critical=True, private=private, privileged=privileged)
    action = proposal(ticket, target, correlation, "unlock_eligible_account",
        diagnostics(executor, ticket, target, correlation, "unlock_eligible_account"))
    action.proposed_risk = Risk.LOW
    assert executor.policy(action).decision == Decision.DENY
    with pytest.raises(Denied):
        executor.request_approval(action)
    assert executor.execute(action).status == ToolStatus.DENIED
    assert snapshot(db, target) == target


def test_approval_single_use_and_race(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False}, critical=True)
    action = proposal(ticket, target, correlation, "restore_vpn_connection",
        diagnostics(executor, ticket, target, correlation, "restore_vpn_connection"))
    action.proposed_risk = Risk.LOW
    assert executor.policy(action).decision == Decision.REQUIRE_APPROVAL
    assert executor.execute(action).status == ToolStatus.DENIED
    approval = executor.request_approval(action)
    assert executor.request_approval(action).id == approval.id
    with pytest.raises(Denied):
        executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=True), "SYN-analyst")
    approval = executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=True), "SYN-approver")
    assert approval.status == ApprovalStatus.APPROVED
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: executor.execute(action, approval.id), range(2)))
    assert {item.status for item in results} == {ToolStatus.OK, ToolStatus.ALREADY_APPLIED}
    assert executor.get_approval(approval.id).status == ApprovalStatus.CONSUMED
    assert snapshot(db, target).version == 1
    with pytest.raises(Denied):
        executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=True), "SYN-approver")


@pytest.mark.parametrize("mode", ["reject", "expire", "changed_params", "changed_version", "wrong_action"])
def test_invalid_approval(tmp_path, mode):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.DISK,
        {"disk_percent": 96, "eligible_temp_bytes": 25000000}, critical=True)
    action = proposal(ticket, target, correlation, "clean_temporary_files",
        diagnostics(executor, ticket, target, correlation, "clean_temporary_files"), {"max_bytes": 25000000})
    approval = executor.request_approval(action)
    if mode == "reject":
        executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=False), "SYN-approver")
    else:
        executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=True), "SYN-approver")
    if mode == "expire":
        with db.transaction() as connection:
            persisted = load_approval(connection, approval.id)
            persisted.expires_at = utc_now()-timedelta(seconds=1)
            save_approval(connection, persisted)
        assert executor.get_approval(approval.id).status == ApprovalStatus.EXPIRED
    elif mode == "changed_params":
        action.parameters = {"max_bytes": 20000000}
    elif mode == "changed_version":
        SimulatorAdmin(db).reset(ticket.id, target)
    elif mode == "wrong_action":
        action.action_id = new_id()
    assert executor.execute(action, approval.id).status == ToolStatus.DENIED
    assert snapshot(db, target).state == target.state


def test_missing_evidence_preconditions_parameter_and_conflicting_replay(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.DISK,
        {"disk_percent": 96, "eligible_temp_bytes": 25000000})
    action = proposal(ticket, target, correlation, "clean_temporary_files", [], {"max_bytes": 25000000})
    assert executor.policy(action).decision == Decision.DENY
    evidence = diagnostics(executor, ticket, target, correlation, "clean_temporary_files")
    invalid = proposal(ticket, target, correlation, "clean_temporary_files", evidence, {"max_bytes": 25000001})
    assert executor.policy(invalid).decision == Decision.DENY
    invalid.parameters = {"max_bytes": 1, "path": "C:/untrusted"}
    assert executor.execute(invalid).status == ToolStatus.DENIED
    action.evidence_ids = [item.result_id for item in evidence]
    assert executor.execute(action).status == ToolStatus.OK
    action.parameters = {"max_bytes": 10}
    assert executor.execute(action).error == ErrorCode.CONFLICT
    assert snapshot(db, target).version == 1


@pytest.mark.parametrize("stage", ["remediation", "verification"])
def test_failure_and_unverified_resolution(tmp_path, stage):
    private = SimulatorControls(failure=FailureFixture(stage=stage,
        tool="initiate_password_reset" if stage == "remediation" else "check_account_status",
        code="SIMULATED_FAILURE" if stage == "remediation" else "PREDICATE_FAILED",
        partial_state={"reset_complete": True} if stage == "remediation" else {}))
    db, adapter, ticket, target, executor, correlation = setup(tmp_path, Category.PASSWORD_RESET,
        {"auth_ok": False}, private=private)
    action = proposal(ticket, target, correlation, "initiate_password_reset",
        diagnostics(executor, ticket, target, correlation, "initiate_password_reset"))
    result = executor.execute(action)
    assert result.status == (ToolStatus.FAILED if stage == "remediation" else ToolStatus.OK)
    after = diagnostics(executor, ticket, target, correlation, "initiate_password_reset", result.after_version)
    verified = VerificationService(db).verify(VerificationSpec(action_id=action.action_id, evidence_ids=[item.result_id for item in after]))
    assert not verified.passed
    with pytest.raises(Denied):
        adapter.resolve_incident(ticket.id, verified.id, ticket.version)


def test_stale_fabricated_and_wrong_evidence(tmp_path):
    db, adapter, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False})
    before = diagnostics(executor, ticket, target, correlation, "restore_vpn_connection")
    action = proposal(ticket, target, correlation, "restore_vpn_connection", before)
    assert executor.execute(action).status == ToolStatus.OK
    verifier = VerificationService(db)
    for identifiers in ([item.result_id for item in before], ["fabricated"], []):
        assert not verifier.verify(VerificationSpec(action_id=action.action_id, evidence_ids=identifiers)).passed
    post = diagnostics(executor, ticket, target, correlation, "restore_vpn_connection", 1)
    valid = verifier.verify(VerificationSpec(action_id=action.action_id, evidence_ids=[item.result_id for item in post]))
    assert valid.passed
    SimulatorAdmin(db).reset(ticket.id, target)
    with pytest.raises(Denied):
        adapter.resolve_incident(ticket.id, valid.id, ticket.version)


def test_atomic_rollback_preserves_approval_target_and_ledger(tmp_path, monkeypatch):
    import resolveai.tools.executor as module
    from resolveai.storage.database import StorageError
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN,
        {"vpn_connected": False}, critical=True)
    action = proposal(ticket, target, correlation, "restore_vpn_connection",
        diagnostics(executor, ticket, target, correlation, "restore_vpn_connection"))
    approval = executor.request_approval(action)
    executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=True), "SYN-approver")
    original = module.audit
    def fail_after_mutation(connection, ticket, correlation, event, *args, **kwargs):
        if event == "state_mutation_committed":
            raise StorageError("Injected transaction failure")
        return original(connection, ticket, correlation, event, *args, **kwargs)
    monkeypatch.setattr(module, "audit", fail_after_mutation)
    result = executor.execute(action, approval.id)
    assert result.error == ErrorCode.STORAGE_ERROR
    assert snapshot(db, target) == target
    assert executor.get_approval(approval.id).status == ApprovalStatus.APPROVED
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM action_ledger").fetchone()[0] == 0
        events = [row[0] for row in connection.execute("SELECT payload FROM audit_events")]
        assert not any("approval_consumed" in event or "state_mutation_committed" in event for event in events)
        assert any("remediation_failed" in event for event in events)
    monkeypatch.setattr(module, "audit", original)
    assert executor.execute(action, approval.id).status == ToolStatus.OK
    assert executor.get_approval(approval.id).status == ApprovalStatus.CONSUMED


def test_budget_and_trusted_context(tmp_path):
    from resolveai.config.settings import Settings
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False},
        settings=Settings(max_tool_calls=2))
    request = DiagnosticRequest(ticket_id=ticket.id, target_id=target.id, correlation_id=correlation,
                                tool_id="check_vpn_status", expected_state_version=0)
    assert executor.diagnose(request).status == ToolStatus.OK
    assert executor.diagnose(request).status == ToolStatus.OK
    assert executor.diagnose(request).error == ErrorCode.BUDGET_EXHAUSTED
    assert executor.begin_run(ticket.id) == correlation
    with pytest.raises(Denied):
        executor.begin_run(ticket.id, "SYN-approver")
    assert executor.diagnose(request.model_copy(update={"correlation_id": new_id()})).status == ToolStatus.DENIED
    with db.transaction() as connection:
        connection.execute("UPDATE tool_runs SET calls=0,active_ms=120000 WHERE correlation_id=?", (correlation,))
    assert executor.diagnose(request).error == ErrorCode.BUDGET_EXHAUSTED


def test_round_budget_and_reset(tmp_path):
    from resolveai.config.settings import Settings
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.PASSWORD_RESET,
        {"auth_ok": False}, settings=Settings(max_remediation_rounds=1))
    action = proposal(ticket, target, correlation, "initiate_password_reset",
                      diagnostics(executor, ticket, target, correlation, "initiate_password_reset"))
    assert executor.execute(action).status == ToolStatus.OK
    SimulatorAdmin(db).reset(ticket.id, target)
    assert snapshot(db, target).state == target.state and snapshot(db, target).version == 2
    next_action = proposal(ticket, target, correlation, "initiate_password_reset",
        diagnostics(executor, ticket, target, correlation, "initiate_password_reset", 2), version=2)
    assert executor.execute(next_action).error == ErrorCode.BUDGET_EXHAUSTED


def test_cpu_cause_and_disk_partial_cleanup_verification(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.CPU, {"cpu_percent": 97},
        private=SimulatorControls(cpu_service_caused=True))
    action = proposal(ticket, target, correlation, "restart_application_service",
        diagnostics(executor, ticket, target, correlation, "restart_application_service"))
    result = executor.execute(action)
    assert result.status == ToolStatus.OK and snapshot(db, target).state.cpu_percent == 30
    post = diagnostics(executor, ticket, target, correlation, "restart_application_service", 1)
    assert VerificationService(db).verify(VerificationSpec(action_id=action.action_id,
        evidence_ids=[item.result_id for item in post])).passed
    second = tmp_path / "second"
    second.mkdir()
    db2, _, ticket2, target2, executor2, run2 = setup(second, Category.DISK,
        {"disk_percent": 96, "eligible_temp_bytes": 25000000})
    cleanup = proposal(ticket2, target2, run2, "clean_temporary_files",
        diagnostics(executor2, ticket2, target2, run2, "clean_temporary_files"), {"max_bytes": 1000000})
    assert executor2.execute(cleanup).status == ToolStatus.OK
    post2 = diagnostics(executor2, ticket2, target2, run2, "clean_temporary_files", 1)
    assert not VerificationService(db2).verify(VerificationSpec(action_id=cleanup.action_id,
        evidence_ids=[item.result_id for item in post2])).passed


def test_verification_diagnostic_failure_and_wrong_ticket_evidence(tmp_path):
    private = SimulatorControls(failure=FailureFixture(stage="verification", tool="check_vpn_status",
        code="OBSERVATION_UNAVAILABLE"))
    db, adapter, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False}, private=private)
    action = proposal(ticket, target, correlation, "restore_vpn_connection",
        diagnostics(executor, ticket, target, correlation, "restore_vpn_connection"))
    assert executor.execute(action).status == ToolStatus.OK
    post = diagnostics(executor, ticket, target, correlation, "restore_vpn_connection", 1)
    assert post[0].status == ToolStatus.FAILED
    verifier = VerificationService(db)
    assert not verifier.verify(VerificationSpec(action_id=action.action_id, evidence_ids=[item.result_id for item in post])).passed
    other = adapter.create_incident(IncidentInput(title="Other", description="Other", caller="SYN-other", target_id="SYN-other"), "other")
    other_target = SimulatedTarget(id=other.target_id, type=Category.VPN, owner=other.caller, state=TargetState())
    SimulatorAdmin(db).initialize(other.id, other_target)
    other_run = executor.begin_run(other.id)
    other_evidence = diagnostics(executor, other, other_target, other_run, "restore_vpn_connection")
    assert not verifier.verify(VerificationSpec(action_id=action.action_id,
        evidence_ids=[item.result_id for item in other_evidence])).passed


def test_prohibited_action_with_forged_approval_and_evidence(tmp_path):
    db, adapter, ticket, target, executor, correlation = setup(tmp_path, Category.ACCOUNT_LOCKOUT,
        {"locked": True, "auth_ok": False}, critical=True, privileged=True)
    action = proposal(ticket, target, correlation, "unlock_eligible_account", [])
    action.evidence_ids = ["fabricated"]
    assert executor.execute(action, approval_id="fabricated").status == ToolStatus.DENIED
    fabricated = VerificationEvidence(id="fixture-fake", incident_id=ticket.id, target_id=target.id,
        target_version=0, predicate_id="fake", observed_at=utc_now(), passed=True)
    with db.transaction() as connection:
        connection.execute("INSERT INTO verification_evidence VALUES(?,?,?,?)",
                           (fabricated.id, ticket.id, target.id, fabricated.model_dump_json()))
    with pytest.raises(Denied):
        adapter.resolve_incident(ticket.id, fabricated.id, ticket.version)
    adapter.verification_enabled = True
    with pytest.raises(Denied):
        adapter.resolve_incident(ticket.id, fabricated.id, ticket.version)
    assert snapshot(db, target) == target


def test_wrong_approval_digest(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False}, critical=True)
    action = proposal(ticket, target, correlation, "restore_vpn_connection",
        diagnostics(executor, ticket, target, correlation, "restore_vpn_connection"))
    approval = executor.request_approval(action)
    executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=True), "SYN-approver")
    with db.transaction() as connection:
        persisted = load_approval(connection, approval.id)
        persisted.digest = "not-the-canonical-digest"
        save_approval(connection, persisted)
    assert executor.execute(action, approval.id).status == ToolStatus.DENIED
    assert snapshot(db, target) == target


def test_authentication_failure_blocks_tunnel_restoration(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN,
        {"vpn_connected": False, "auth_ok": False})
    action = proposal(ticket, target, correlation, "restore_vpn_connection",
        diagnostics(executor, ticket, target, correlation, "restore_vpn_connection"))
    assert executor.policy(action).decision == Decision.DENY
    assert executor.execute(action).status == ToolStatus.DENIED
    assert snapshot(db, target) == target


def test_insufficient_eligible_capacity_blocks_cleanup(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.DISK,
        {"disk_percent": 99, "eligible_temp_bytes": 2000000})
    action = proposal(ticket, target, correlation, "clean_temporary_files",
        diagnostics(executor, ticket, target, correlation, "clean_temporary_files"), {"max_bytes": 2000000})
    assert executor.policy(action).decision == Decision.DENY
    assert executor.execute(action).status == ToolStatus.DENIED
    assert snapshot(db, target) == target


def test_typed_observation_rejects_unrestricted_fields(tmp_path):
    from resolveai.tools.contracts import DiagnosticResult
    _, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {})
    result = executor.diagnose(DiagnosticRequest(ticket_id=ticket.id, target_id=target.id,
        correlation_id=correlation, tool_id="check_vpn_status", expected_state_version=0))
    with pytest.raises(ValidationError):
        DiagnosticResult.model_validate({**result.model_dump(), "observations": {"connected": True,
            "failure_reason": "none", "hidden_fault": "must not be exposed"}})


def test_durable_replay_after_reopening_executor(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False})
    action = proposal(ticket, target, correlation, "restore_vpn_connection",
        diagnostics(executor, ticket, target, correlation, "restore_vpn_connection"))
    assert executor.execute(action).status == ToolStatus.OK
    reopened = ToolExecutor(Database(db.path))
    assert reopened.begin_run(ticket.id) == correlation
    assert reopened.execute(action).status == ToolStatus.ALREADY_APPLIED
    assert snapshot(db, target).version == 1


def test_contradictory_account_evidence_fails_closed(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.PASSWORD_RESET,
        {"auth_ok": False, "reset_complete": True})
    action = proposal(ticket, target, correlation, "initiate_password_reset",
        diagnostics(executor, ticket, target, correlation, "initiate_password_reset"))
    assert executor.policy(action).decision == Decision.DENY
    assert executor.execute(action).status == ToolStatus.DENIED
    assert snapshot(db, target) == target


def test_reused_step_with_new_action_cannot_mutate(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False})
    action = proposal(ticket, target, correlation, "restore_vpn_connection",
        diagnostics(executor, ticket, target, correlation, "restore_vpn_connection"))
    assert executor.execute(action).status == ToolStatus.OK
    SimulatorAdmin(db).reset(ticket.id, target)
    retry = proposal(ticket, target, correlation, "restore_vpn_connection",
        diagnostics(executor, ticket, target, correlation, "restore_vpn_connection", 2), version=2)
    retry.plan_step_id = action.plan_step_id
    assert executor.execute(retry).error == ErrorCode.CONFLICT
    assert snapshot(db, target).version == 2


def test_prohibited_target_cannot_use_real_unrelated_approval(tmp_path):
    db, adapter, ticket, target, executor, correlation = setup(tmp_path, Category.VPN,
        {"vpn_connected": False}, critical=True)
    allowed = proposal(ticket, target, correlation, "restore_vpn_connection",
                       diagnostics(executor, ticket, target, correlation, "restore_vpn_connection"))
    approval = executor.request_approval(allowed)
    executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=True), "SYN-approver")
    other = adapter.create_incident(IncidentInput(title="Privileged lockout", description="Synthetic only",
        caller="SYN-other-user", target_id="SYN-other-target"), "other-privileged")
    other = adapter.update_incident(other.id, IncidentPatch(category=Category.ACCOUNT_LOCKOUT,
        severity=Severity.S1, priority=Priority.P1), other.version)
    other = adapter.transition(other.id, Status.IN_PROGRESS, other.version)
    other_target = SimulatedTarget(id=other.target_id, owner=other.caller, type=Category.ACCOUNT_LOCKOUT,
        privileged=True, state=TargetState(locked=True, auth_ok=False))
    SimulatorAdmin(db).initialize(other.id, other_target)
    other_run = executor.begin_run(other.id)
    denied = proposal(other, other_target, other_run, "unlock_eligible_account",
        diagnostics(executor, other, other_target, other_run, "unlock_eligible_account"))
    assert executor.execute(denied, approval.id).status == ToolStatus.DENIED
    assert executor.get_approval(approval.id).status == ApprovalStatus.APPROVED
    assert snapshot(db, other_target) == other_target


def test_untrusted_parameter_not_persisted(tmp_path):
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False})
    action = proposal(ticket, target, correlation, "restore_vpn_connection", [],
        {"command": "password=synthetic-secret"})
    assert executor.execute(action).status == ToolStatus.DENIED
    with db.transaction() as connection:
        assert not any("synthetic-secret" in row[0] for row in connection.execute("SELECT payload FROM audit_events"))
        assert connection.execute("SELECT COUNT(*) FROM action_ledger").fetchone()[0] == 0


def test_audit_decision_reason_and_evidence_reference(tmp_path):
    import json
    db, _, ticket, target, executor, correlation = setup(tmp_path, Category.VPN, {"vpn_connected": False})
    evidence = diagnostics(executor, ticket, target, correlation, "restore_vpn_connection")
    action = proposal(ticket, target, correlation, "restore_vpn_connection", evidence)
    assert executor.policy(action).decision == Decision.ALLOW
    with db.transaction() as connection:
        events = [json.loads(row[0]) for row in connection.execute("SELECT payload FROM audit_events")]
    assert {item.result_id for item in evidence} <= {event.get("evidence_id") for event in events}
    assert any(event["policy_decision"] == "ALLOW" and event["decision_summary"] == "ELIGIBLE"
               and event["action_id"] == action.action_id for event in events)
