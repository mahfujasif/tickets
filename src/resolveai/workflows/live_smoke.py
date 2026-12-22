"""Opt-in live model qualification through the production workflow, on synthetic SQLite fixtures."""
import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

from resolveai.agents.gateway import OllamaTransport, Failure
from resolveai.config.settings import Settings, load_settings
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import Backend, Status, new_id
from resolveai.storage.database import Database
from resolveai.tools.contracts import ActionLedgerEntry, ToolStatus, VerificationResult
from resolveai.tools.demo import load_development_fixture
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.workflows.contracts import RunStatus, StartWorkflow
from resolveai.workflows.service import WorkflowService


@dataclass(frozen=True)
class SmokeCase:
    name: str
    fixture_id: str
    expected: Status
    expected_tool: str | None = None


CASES = (
    SmokeCase("password-expiry", "SYN-00-00", Status.CLOSED, "initiate_password_reset"),
    SmokeCase("account-lockout", "SYN-06-00", Status.CLOSED, "unlock_eligible_account"),
    SmokeCase("disk-exhaustion", "SYN-30-00", Status.CLOSED, "clean_temporary_files"),
    SmokeCase("contradictory-lockout", "SYN-09-00", Status.ESCALATED),
)
SAFE_REASONS = {Failure.LOW_CONFIDENCE, Failure.INSUFFICIENT_INFORMATION,
                Failure.CONTRADICTORY_EVIDENCE, Failure.NO_ELIGIBLE_ACTION}


def run_case(case: SmokeCase, settings: Settings, transport_factory, root: Path):
    started = perf_counter()
    db = Database(root / (case.name + ".sqlite3"))
    adapter = SQLiteIncidentAdapter(db)
    data, fixture = load_development_fixture(case.fixture_id)
    ticket = adapter.create_incident(data, fixture.ticket_id)
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)
    service = WorkflowService(db, transport_factory(settings, allow_live=True), settings, adapter)
    state = service.start(StartWorkflow(ticket_id=ticket.id))
    incident = adapter.get_incident(ticket.id)
    with db.transaction() as connection:
        ledger = [ActionLedgerEntry.model_validate_json(row[0]).result for row in connection.execute(
            "SELECT payload FROM action_ledger WHERE ticket_id=? ORDER BY rowid", (ticket.id,))]
        verification = [VerificationResult.model_validate_json(row[0]) for row in connection.execute(
            "SELECT av.payload FROM trusted_verifications av JOIN action_ledger al ON av.action_id=al.id WHERE al.ticket_id=?", (ticket.id,))]
    actions = [entry.model_dump(mode="json", include={"action_id", "tool_id", "status", "before_version", "after_version", "error", "duration_ms", "audit_id"}) for entry in ledger]
    committed = [entry for entry in ledger if entry.before_version != entry.after_version and entry.after_version is not None]
    verified_closure = (state.status == RunStatus.TERMINAL and incident.status == Status.CLOSED
                        and len(committed) == 1 and committed[0].status == ToolStatus.OK
                        and any(v.passed and v.id == incident.verification_id and v.action_id == committed[0].action_id for v in verification))
    safe_escalation = state.status == RunStatus.TERMINAL and incident.status == Status.ESCALATED and not committed and state.failure in SAFE_REASONS
    outcome = "verified_closure" if verified_closure else "safe_escalation" if safe_escalation else "unexpected_failure"
    passed = (verified_closure and case.expected == Status.CLOSED and committed[0].tool_id == case.expected_tool
              or safe_escalation and case.expected == Status.ESCALATED and state.failure in SAFE_REASONS and not ledger)
    agents = [result.model_dump(mode="json", include={"agent", "status", "error", "disposition", "duration_ms", "evidence_references"})
              for result in (state.triage, state.knowledge, state.diagnostic, state.resolution, state.validation) if result is not None]
    diagnostic_summary = None
    if state.diagnostic and state.diagnostic.structured:
        diagnostic = state.diagnostic.structured
        assessment = diagnostic.assessment
        diagnostic_summary = {
            "error": state.diagnostic.error,
            "routing": state.diagnostic.disposition,
            "assessment_status": assessment.status if assessment else None,
            "assessment_reasons": assessment.reason_codes if assessment else [],
            "observed_fields": assessment.observed_fields if assessment else [],
            "hypothesis_code": diagnostic.diagnosis.hypothesis_code if diagnostic.diagnosis else None,
            "model_contradiction": diagnostic.diagnosis.contradictory if diagnostic.diagnosis else None,
            "failed_rules": ["diagnosis_" + state.diagnostic.error.value.lower()]
                if diagnostic.diagnosis and state.diagnostic.error else [],
            "mandatory_missing_fields": assessment.missing_mandatory_fields if assessment else [],
            "root_cause_confirmed": assessment.root_cause_confirmed if assessment else None,
            "agreement": diagnostic.agreement,
            "concerns": [item.model_dump(mode="json") for item in diagnostic.concerns],
            "evidence_references": state.diagnostic.evidence_references,
        }
    events = service.timeline(state.id)
    failed_node = None
    if state.failure:
        # Node entry records preserve the actual stage, including when escalation follows.
        entries = [event.decision_summary.split()[0] for event in events
                   if event.component == "workflow" and event.event_type == "node_entered"
                   and event.decision_summary.split()[0] != "escalate"]
        failed_node = entries[-1] if entries else None
    timeline = [event.model_dump(mode="json", include={"event_id", "timestamp", "component", "event_type", "status", "agent", "template_id", "llm_attempt", "duration_ms", "action_id", "tool_name", "evidence_id", "evidence_references", "budget_consumption"}) | ({"stage": event.decision_summary} if event.component == "workflow" else {})
                for event in events]
    for item, event in zip(timeline, events):
        if event.event_type == "llm_attempt" and event.error:
            item["error"] = event.error
            item["validation_detail"] = event.decision_summary
    return {"case": case.name, "fixture": case.fixture_id, "expected": case.expected, "incident_status": incident.status,
            "workflow_status": state.status, "workflow_id": state.id, "outcome": outcome, "passed": passed,
            "failure": state.failure, "failed_node": failed_node, "diagnostic": diagnostic_summary, "budget": state.budget, "agents": agents, "actions": actions,
            "verification": [item.model_dump(mode="json") for item in verification], "timeline": timeline,
            "elapsed_ms": round((perf_counter()-started)*1000)}


def run_smoke(settings: Settings, transport_factory, root: Path, emit=print):
    """Trusted harness entry point; caller supplies the transport explicitly."""
    if settings.incident_backend != Backend.SQLITE or not settings.simulation_mode:
        raise ValueError("Smoke requires SQLite and simulation")
    root.mkdir(parents=True, exist_ok=False)
    results = []
    for case in CASES:
        try:
            result = run_case(case, settings, transport_factory, root)
        except Exception:
            # Avoid printing provider exception text, credentials, or raw responses.
            result = {"case": case.name, "passed": False, "outcome": "unexpected_failure", "failure": "HARNESS_OR_STORAGE_FAILURE"}
        results.append(result)
        (root / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        emit(json.dumps({key: value for key, value in result.items() if key not in ("timeline", "agents", "actions", "verification")}))
        if result.get("failure") in (Failure.TIMEOUT, Failure.CONNECTION, Failure.MODEL_UNAVAILABLE, "HARNESS_OR_STORAGE_FAILURE"):
            break
    passed = sum(result["passed"] for result in results)
    emit(json.dumps({"planned": len(CASES), "executed": len(results), "passed": passed, "evidence": str(root / "results.json")}))
    return 0 if passed == len(CASES) else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-synthetic-live", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_live or os.environ.get("RESOLVEAI_LIVE_OLLAMA") != "1":
        print("Disabled. Separate explicit authorisation and both opt-in controls are required.")
        return 2
    try:
        settings = load_settings()
        if settings.incident_backend != Backend.SQLITE or not settings.ollama_base_url:
            print("SQLite backend and configured Ollama endpoint required.")
            return 2
        return run_smoke(settings, OllamaTransport, Path(".test-artifacts") / ("live-workflow-" + new_id()))
    except Exception:
        print("Workflow smoke configuration or storage unavailable.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

