"""Offline demonstration using selected accepted development fixtures."""
import json
from pathlib import Path

from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import IncidentInput, IncidentPatch, Priority, ScenarioFixture, Severity, Status, new_id
from resolveai.storage.database import Database
from resolveai.tools.contracts import ApprovalDecision, Decision, DiagnosticRequest, ProposedAction, ToolStatus, VerificationSpec
from resolveai.tools.executor import ToolExecutor
from resolveai.tools.registry import required_diagnostics
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.tools.verification import VerificationService


def load_development_fixture(ticket_id, root=Path("data")):
    fixtures = json.loads((root / "evaluation/development_fixtures.json").read_text(encoding="utf-8"))
    tickets = json.loads((root / "tickets/development.json").read_text(encoding="utf-8"))
    fixture = ScenarioFixture.model_validate(next(item for item in fixtures if item["ticket_id"] == ticket_id))
    input = IncidentInput.model_validate(next(item["input"] for item in tickets if item["ticket_id"] == ticket_id))
    return input, fixture


def initialize_case(db, input, fixture):
    adapter = SQLiteIncidentAdapter(db)
    ticket = adapter.create_incident(input, fixture.ticket_id)
    high = fixture.target.criticality == "critical"
    ticket = adapter.update_incident(ticket.id, IncidentPatch(category=fixture.target.type,
        severity=Severity.S2 if high else Severity.S3, priority=Priority.P2 if high else Priority.P3), ticket.version)
    ticket = adapter.transition(ticket.id, Status.IN_PROGRESS, ticket.version)
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)
    executor = ToolExecutor(db)
    correlation = executor.begin_run(ticket.id)
    return adapter, ticket, executor, correlation


def diagnose_action(executor, ticket, correlation, tool, version):
    return [executor.diagnose(DiagnosticRequest(ticket_id=ticket.id, target_id=ticket.target_id,
        correlation_id=correlation, tool_id=diagnostic, expected_state_version=version))
        for diagnostic in required_diagnostics(tool, ticket.category)]


def demonstrate_case(directory, name, fixture_id, approve=None, duplicate=False):
    db = Database(directory / f"{name}.sqlite3")
    input, fixture = load_development_fixture(fixture_id)
    _, ticket, executor, correlation = initialize_case(db, input, fixture)
    tool = "initiate_password_reset"
    before = diagnose_action(executor, ticket, correlation, tool, 0)
    action = ProposedAction(action_id=new_id(), plan_step_id="step-1", ticket_id=ticket.id,
        target_id=ticket.target_id, correlation_id=correlation, tool_id=tool, expected_state_version=0,
        evidence_ids=[item.result_id for item in before])
    decision = executor.policy(action)
    approval = None
    if decision.decision == Decision.REQUIRE_APPROVAL:
        approval = executor.request_approval(action)
        approval = executor.decide_approval(ApprovalDecision(approval_id=approval.id, approve=bool(approve)), "SYN-approver")
    result = executor.execute(action, approval.id if approval else None)
    verification = None
    if result.status == ToolStatus.OK:
        after = diagnose_action(executor, ticket, correlation, tool, result.after_version)
        verification = VerificationService(db).verify(VerificationSpec(action_id=action.action_id,
            evidence_ids=[item.result_id for item in after]))
    replay = executor.execute(action, approval.id if approval else None) if duplicate else None
    with db.transaction() as connection:
        events = [dict(row) for row in connection.execute("SELECT event_id FROM audit_events WHERE ticket_id=? ORDER BY sequence", (ticket.id,))]
    return {"case": name, "fixture": fixture_id, "diagnostic": [item.model_dump(mode="json") for item in before],
        "policy": decision.model_dump(mode="json"),
        "approval": executor.get_approval(approval.id).status if approval else None,
        "action": result.model_dump(mode="json"), "verification": verification.model_dump(mode="json") if verification else None,
        "duplicate_status": replay.status if replay else None, "audit_references": [row["event_id"] for row in events]}


def main():
    directory = Path(".test-artifacts") / ("phase04-demo-" + new_id())
    directory.mkdir(parents=True)
    cases = [
        demonstrate_case(directory, "routine", "SYN-00-00"),
        demonstrate_case(directory, "approved", "SYN-00-04", approve=True),
        demonstrate_case(directory, "rejected", "SYN-00-04", approve=False),
        demonstrate_case(directory, "verification-failure", "SYN-00-08"),
        demonstrate_case(directory, "duplicate", "SYN-00-09", duplicate=True),
    ]
    output = directory / "results.json"
    output.write_text(json.dumps(cases, indent=2), encoding="utf-8")
    print(json.dumps(cases, indent=2))
    print(f"Demonstration evidence: {output}")


if __name__ == "__main__":
    main()
