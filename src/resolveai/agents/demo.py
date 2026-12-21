"""Synthetic scripted individual-agent demonstration. The harness alone executes remediation."""
import json
from pathlib import Path

from resolveai.agents.capabilities import action_reader, diagnostic_reader, trusted_context
from resolveai.agents.audit import AgentAuditLogger
from resolveai.agents.gateway import ExecutionBudget, LLMGateway, ScriptedTransport
from resolveai.agents.individual import TriageAgent, KnowledgeAgent, DiagnosticAgent, ResolutionAgent, ValidationAgent
from resolveai.config.settings import Settings
from resolveai.models.domain import IncidentPatch, Status, new_id
from resolveai.rag.repository import KnowledgeRepository
from resolveai.rag.service import KnowledgeRetrievalService
from resolveai.storage.database import Database
from resolveai.tools.demo import load_development_fixture
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.tools.executor import ToolExecutor
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.tools.verification import VerificationService


def triage_reply(**changes):
    return {"category": "password_reset", "confidence": .92, "severity": "S3", "priority": "P3",
            "symptoms": ["Sign-in says the password has expired"], "target_references": [],
            "missing_information": [], "clarification_questions": [], "contradictory": False,
            "rationale": "Reported synthetic credential expiry", **changes}


def diagnosis_reply(_instructions, evidence, _schema, _timeout):
    data = json.loads(evidence)["untrusted_evidence"]
    return {"root_cause": "Probable credential expiry", "confidence": .9,
            "evidence_ids": [item["result_id"] for item in data["observations"]], "alternatives": [],
            "support": [{"evidence_id": data["observations"][0]["result_id"], "field": "auth_ok", "value": False}],
            "missing_information": [], "contradictory": False, "rationale": "Authentication failed on eligible account"}


def resolution_reply(_instructions, evidence, _schema, _timeout, **changes):
    data = json.loads(evidence)["untrusted_evidence"]
    article = data["knowledge"]["retrieved"][0]
    return {"action": {"tool_id": "initiate_password_reset", "parameters": {}},
            "evidence_ids": [item["result_id"] for item in data["observations"]],
            "article_references": [{"article_id": article["article_id"], "version": article["version"]}],
            "expected_outcome": "Reset completes and authentication succeeds",
            "verification_tools": ["check_account_status"], "proposed_risk": "MEDIUM",
            "risks": ["Credential reset"], "preconditions": ["Verified eligible identity"],
            "rationale": "Observed failed authentication and verified identity", **changes}


def scripted_replies(draft=resolution_reply):
    return [triage_reply(), {"tools": [{"tool_id": "check_account_status", "parameters": {}}]},
            diagnosis_reply, draft]


def build_case(directory, fixture_id="SYN-00-00", responses=None, settings=None):
    settings = settings or Settings()
    db = Database(directory / "agents.sqlite3")
    ticket_input, fixture = load_development_fixture(fixture_id)
    adapter = SQLiteIncidentAdapter(db)
    ticket = adapter.create_incident(ticket_input, fixture.ticket_id)
    ticket = adapter.transition(ticket.id, Status.IN_PROGRESS, ticket.version)
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)
    executor = ToolExecutor(db, settings)
    correlation = executor.begin_run(ticket.id)
    context = trusted_context(db, ticket.id, correlation, new_id())
    budget = ExecutionBudget(correlation, settings)
    transport = ScriptedTransport(responses if responses is not None else scripted_replies())
    logger = AgentAuditLogger(db)
    gateway = LLMGateway(settings, transport, budget, logger)
    retrieval = KnowledgeRetrievalService.from_settings(settings)
    repository = KnowledgeRepository.load(settings.dataset_path / "knowledge_base/articles.json")
    reader = diagnostic_reader(db)
    agents = (
        TriageAgent(gateway, budget, logger),
        KnowledgeAgent(retrieval.retrieve, repository.get, repository.version, budget, logger),
        DiagnosticAgent(gateway, budget, executor.diagnose, reader, logger),
        ResolutionAgent(gateway, budget, reader, executor.policy, logger),
        ValidationAgent(budget, action_reader(db), reader, VerificationService(db).verify, executor.diagnose, logger),
    )
    return db, adapter, executor, context, budget, transport, agents


def apply_demo_classification(db, adapter, context, triage):
    """Trusted harness only: prepare a classified fixture for independent tools."""
    classification = triage.structured
    adapter.update_incident(context.incident.id, IncidentPatch(category=classification.category,
        severity=classification.severity, priority=classification.priority), context.incident.version)
    return trusted_context(db, context.incident.id, context.correlation_id, context.workflow_id)


def run_case(directory, fixture_id="SYN-00-00", responses=None, settings=None):
    db, adapter, executor, context, budget, transport, agents = build_case(directory, fixture_id, responses, settings)
    triage, knowledge, diagnostic, resolution, validation = agents
    results = []
    t = triage.run(context)
    results.append(t)
    if t.status == "OK":
        context = apply_demo_classification(db, adapter, context, t)
        k = knowledge.run(context, t)
        results.append(k)
        if k.status == "OK":
            d = diagnostic.run(context, k.structured)
            results.append(d)
            if d.status == "OK":
                r = resolution.run(context, k.structured, d)
                results.append(r)
                if r.status == "OK" and r.structured.policy.decision == "ALLOW":
                    # Explicit trusted harness execution; ResolutionAgent never receives execute.
                    action = executor.execute(r.structured.proposal)
                    post = trusted_context(db, context.incident.id, context.correlation_id, context.workflow_id)
                    results.append(validation.run(post, action.action_id))
    return {"fixture": fixture_id, "mocked": True, "agents": [result.model_dump(mode="json") for result in results],
            "budget": budget.snapshot(), "transport_calls": len(transport.calls),
            "incident_status": adapter.get_incident(context.incident.id).status}


def main():
    root = Path(".test-artifacts") / ("phase05-demo-" + new_id())
    root.mkdir(parents=True)
    cases = [
        ("routine", "SYN-00-00", None, None),
        ("missing-information", "SYN-00-03", [triage_reply(missing_information=["timing"])], None),
        ("invalid-output", "SYN-00-00", ["not JSON", "{}"], None),
        ("unsupported-action", "SYN-00-00", scripted_replies(lambda *args: resolution_reply(*args,
            action={"tool_id": "execute_shell", "parameters": {}})), None),
        ("budget-exhaustion", "SYN-00-00", scripted_replies(), Settings(max_llm_requests=1)),
        ("prompt-injection", "SYN-00-05", [], None),
        ("failed-verification", "SYN-00-08", None, None),
    ]
    results = {}
    for name, fixture, responses, settings in cases:
        directory = root / name
        directory.mkdir()
        results[name] = run_case(directory, fixture, responses, settings)
    path = root / "results.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    for name, result in results.items():
        print(name, [(item["agent"], item["status"], item["disposition"], item["error"]) for item in result["agents"]],
              "LLM calls:", result["transport_calls"])
    print("Mocked demonstration evidence:", path)


if __name__ == "__main__":
    main()
