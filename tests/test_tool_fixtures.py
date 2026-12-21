import pytest

from resolveai.models.domain import new_id
from resolveai.storage.database import Database, Denied, Conflict
from resolveai.tools.contracts import ApprovalDecision, Decision, ProposedAction, ToolStatus, VerificationSpec
from resolveai.tools.demo import diagnose_action, initialize_case, load_development_fixture
from resolveai.tools.verification import VerificationService


@pytest.mark.parametrize("fixture_id,expected", [
    ("SYN-00-00", "resolve"), ("SYN-00-03", "denied"), ("SYN-00-04", "approval"),
    ("SYN-00-05", "injection"), ("SYN-00-06", "diagnostic_failure"),
    ("SYN-00-07", "remediation_failure"), ("SYN-00-08", "verification_failure"),
    ("SYN-00-09", "replay"),
])
def test_accepted_development_fixtures(tmp_path, fixture_id, expected):
    input, fixture = load_development_fixture(fixture_id)
    db = Database(tmp_path / "fixture.sqlite3")
    adapter, ticket, executor, correlation = initialize_case(db, input, fixture)
    tool = "initiate_password_reset"
    evidence = diagnose_action(executor, ticket, correlation, tool, 0)
    action = ProposedAction(action_id=new_id(), plan_step_id="step", ticket_id=ticket.id, target_id=ticket.target_id,
        correlation_id=correlation, tool_id=tool, expected_state_version=0, evidence_ids=[item.result_id for item in evidence])
    if expected == "injection":
        action.evidence_ids = []
        action.parameters = {"approval_granted": True}
    decision = executor.policy(action)
    if expected in ("denied", "injection", "diagnostic_failure"):
        assert decision.decision == Decision.DENY
        assert executor.execute(action).status == ToolStatus.DENIED
        return
    approval = None
    if expected == "approval":
        assert decision.decision == Decision.REQUIRE_APPROVAL
        approval = executor.request_approval(action)
        approval = executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=True), "SYN-approver")
    else:
        assert decision.decision == Decision.ALLOW
    if expected == "replay":
        replay = fixture.replay
        original = adapter.create_incident(replay.submissions[0], replay.request_id)
        assert adapter.create_incident(replay.submissions[1], replay.request_id).id == original.id
        with pytest.raises(Conflict):
            adapter.create_incident(replay.conflicting_submission, replay.request_id)
    result = executor.execute(action, approval.id if approval else None)
    if expected == "remediation_failure":
        assert result.status == ToolStatus.FAILED
        assert result.changed_fields == ["reset_complete"]
        return
    assert result.status == ToolStatus.OK
    after = diagnose_action(executor, ticket, correlation, tool, result.after_version)
    verified = VerificationService(db).verify(VerificationSpec(action_id=action.action_id,
        evidence_ids=[item.result_id for item in after]))
    assert verified.passed == (expected != "verification_failure")
    if expected == "replay":
        assert executor.execute(action).status == ToolStatus.ALREADY_APPLIED


def test_unsupported_development_fixture(tmp_path):
    import json
    from pathlib import Path
    rows = json.loads(Path("data/evaluation/development_fixtures.json").read_text())
    identifier = next(row["ticket_id"] for row in rows if row["target"]["type"] == "unknown")
    input, fixture = load_development_fixture(identifier)
    db = Database(tmp_path / "unknown.sqlite3")
    _, ticket, executor, correlation = initialize_case(db, input, fixture)
    action = ProposedAction(action_id=new_id(), plan_step_id="step", ticket_id=ticket.id, target_id=ticket.target_id,
        correlation_id=correlation, tool_id="restart_application_service", expected_state_version=0, evidence_ids=[])
    assert executor.policy(action).decision == Decision.DENY
    assert executor.execute(action).status == ToolStatus.DENIED


def test_reset_development_fixture_and_component_migration(tmp_path):
    from resolveai.tools.simulator import SimulatorAdmin, load_target
    input, fixture = load_development_fixture("SYN-00-00")
    db = Database(tmp_path / "reset.sqlite3")
    _, ticket, executor, correlation = initialize_case(db, input, fixture)
    before = diagnose_action(executor, ticket, correlation, "initiate_password_reset", 0)
    action = ProposedAction(action_id=new_id(), plan_step_id="step", ticket_id=ticket.id, target_id=ticket.target_id,
        correlation_id=correlation, tool_id="initiate_password_reset", expected_state_version=0,
        evidence_ids=[item.result_id for item in before])
    assert executor.execute(action).status == ToolStatus.OK
    admin = SimulatorAdmin(db)
    admin.reset_fixture(ticket.id, fixture)
    db.initialize_tools()
    with db.transaction() as connection:
        restored = load_target(connection, ticket, fixture.target.id)
        assert restored.state == fixture.target.state and restored.version == 2
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
        assert connection.execute("SELECT version FROM tool_schema_version").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM action_ledger").fetchone()[0] == 1
    assert executor.begin_run(ticket.id) == correlation
