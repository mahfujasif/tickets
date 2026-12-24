"""Development-only regressions for agent guidance and existing safety gates."""
import json
from datetime import timedelta

import pytest

from resolveai.agents.contracts import Diagnosis
from resolveai.agents.demo import build_case, resolution_reply, triage_reply
from resolveai.agents.evidence_assessment import assess_evidence
from resolveai.agents.gateway import Failure, ScriptedTransport
from resolveai.agents.individual import diagnostic_plan_payload, diagnosis_error, triage_payload
from resolveai.agents.prompts import DIAGNOSIS
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import Category, IncidentInput, SimulatedTarget, Status, TargetState, ScenarioFixture, utc_now
from resolveai.storage.database import Database
from resolveai.tools.registry import ToolRegistry
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.workflows.contracts import StartWorkflow
from resolveai.workflows.service import WorkflowService
from test_hybrid_assessment import SCOPE, observation
from test_agents import prepared


@pytest.mark.parametrize('confidence,error', [(.69, Failure.LOW_CONFIDENCE), (.70, None)])
def test_triage_omits_empty_hints_and_preserves_confidence_gate(tmp_path, confidence, error):
    def classify(instructions, evidence, schema, timeout):
        data = json.loads(evidence)['untrusted_evidence']
        assert 'reported_severity' not in data and 'reported_priority' not in data
        assert 'how strongly the reported symptoms support the chosen category' in instructions
        return triage_reply(confidence=confidence)

    _, _, _, context, _, _, agents = build_case(tmp_path, responses=[classify])
    result = agents[0].run(context)
    assert result.error == error
    assert result.structured.confidence == confidence


def test_triage_preserves_supplied_hint_independently():
    data = triage_payload({'title': 'Synthetic report', 'description': 'Synthetic symptom',
                           'target_id': 'SYN-dev-target', 'severity': None, 'priority': 'P2'})
    assert data['reported_priority'] == 'P2' and 'reported_severity' not in data


def test_database_plan_preserves_alternative_observations():
    tools = [tool for tool in ToolRegistry().list_tools()
             if not tool.mutating and Category.DATABASE in tool.target_types]
    payload = diagnostic_plan_payload({}, {}, tools, Category.DATABASE)
    assert payload['mandatory_observations'] == ['inspect_connection_pool OR check_database_connectivity']
    assert payload['supplemental_checks'] == ['check_network_connectivity']


@pytest.mark.parametrize('include_mail_check', [True, False])
def test_synthetic_mail_plan_preserves_approval_and_missing_evidence_gates(tmp_path, include_mail_check):
    db = Database(tmp_path / 'development-mail.sqlite3')
    adapter = SQLiteIncidentAdapter(db)
    symptom = 'Mail service stopped and email cannot send or receive'
    ticket = adapter.create_incident(IncidentInput(title=symptom, description=symptom,
        target_id='SYN-dev-mail', caller='SYN-dev-user'), 'SYN-dev-mail-request')
    SimulatorAdmin(db).initialize(ticket.id, SimulatedTarget(id=ticket.target_id, owner=ticket.caller,
        type=Category.EMAIL, criticality='critical', state=TargetState(email_available=False, send_receive_ok=False)))

    def plan(instructions, evidence, schema, timeout):
        data = json.loads(evidence)['untrusted_evidence']
        assert 'Cover mandatory_observations first' in instructions
        assert data['mandatory_observations'] == ['check_email_service_status.available', 'check_email_service_status.send_receive_ok']
        assert 'check_network_connectivity' in data['supplemental_checks']
        tools = [{'tool_id': 'check_network_connectivity'}]
        if include_mail_check:
            tools.append({'tool_id': 'check_email_service_status'})
        return {'tools': tools}

    def diagnose(instructions, evidence, schema, timeout):
        data = json.loads(evidence)['untrusted_evidence']
        assert 'an abnormal observation from its supporting tool' in instructions
        assert 'unknown underlying cause' in instructions
        tool = 'check_email_service_status' if include_mail_check else 'check_network_connectivity'
        item = next(item for item in data['observations'] if item['tool_id'] == tool)
        field = 'available' if include_mail_check else 'reachable'
        return {'root_cause': 'unknown', 'hypothesis_code': 'email_unavailable', 'confidence': .88,
                'support': [{'evidence_id': item['result_id'], 'field': field}], 'alternatives': [],
                'missing_information': [], 'contradictory': False, 'rationale': 'Observed simulated mail development scenario'}

    def resolve(*args):
        return resolution_reply(*args, action={'tool_id': 'restore_email_service', 'parameters': {}},
                                verification_tools=['check_email_service_status', 'check_network_connectivity'])

    transport = ScriptedTransport([triage_reply(category='email_connectivity', symptoms=[symptom]), plan, diagnose, resolve])
    result = WorkflowService(db, transport, adapter=adapter).start(StartWorkflow(ticket_id=ticket.id))
    if include_mail_check:
        assert result.incident_status == Status.AWAITING_APPROVAL, result.failure
        assert result.approval and result.policy.decision == 'REQUIRE_APPROVAL'
    else:
        assert result.incident_status == Status.ESCALATED
        assert result.failure == 'INSUFFICIENT_INFORMATION' and result.approval is None
    assert result.budget['remediation_rounds'] == 0
    assert len(transport.calls) == (4 if include_mail_check else 3)


def test_cpu_condition_unknown_cause_and_genuine_contradiction_are_distinct():
    item = observation('check_cpu_utilisation', {'cpu_percent': 88.0, 'simulated_cause': None})
    assessment = assess_evidence(Category.CPU, [item], scope=SCOPE)
    model = Diagnosis(root_cause='unknown', hypothesis_code='cpu_saturation', confidence=.8,
        evidence_ids=[item.result_id], support=[{'evidence_id': item.result_id, 'field': 'cpu_percent', 'value': 88.0}],
        alternatives=[], missing_information=[], contradictory=False, rationale='A synthetic development CPU observation')
    assert 'evidence that actually conflicts' in DIAGNOSIS.instructions
    assert diagnosis_error(model, [item], assessment) is None
    assert diagnosis_error(model.model_copy(update={'contradictory': True}), [item], assessment) == Failure.CONTRADICTORY_EVIDENCE


def test_knowledge_retrieves_outage_from_original_description_when_extraction_is_sparse(tmp_path):
    _, _, _, context, _, _, agents = build_case(tmp_path, responses=[
        triage_reply(category='application_unavailability', symptoms=['HTTP 503', 'Synthetic portal outage'])])
    context = context.model_copy(update={'incident': context.incident.model_copy(update={
        'title': 'Application unavailable after worker exits',
        'description': 'The portal returns HTTP 503. Its application process is stopped and the health probe fails.',
    }), 'target_type': Category.APPLICATION})
    triage = agents[0].run(context)
    result = agents[1].run(context, triage)
    assert result.status == 'OK'
    assert result.structured.query.count('HTTP 503') == 1
    assert 'application unavailability' in result.structured.query
    assert 'Synthetic portal outage' in result.structured.query
    evidence = result.structured.retrieval.evidence[0]
    assert evidence.article_id == 'KB-service-stopped' and evidence.score >= result.structured.retrieval.threshold == .40


@pytest.mark.parametrize('critical', [False, True])
def test_cpu_restart_collects_criticality_before_resolution(tmp_path, critical):
    db = Database(tmp_path / 'development-cpu.sqlite3')
    adapter = SQLiteIncidentAdapter(db)
    symptom = 'Worker process consumes 91 percent CPU and requests are delayed'
    ticket = adapter.create_incident(IncidentInput(title=symptom, description=symptom,
        target_id='SYN-dev-cpu', caller='SYN-dev-user'), 'SYN-dev-cpu-request')
    fixture = ScenarioFixture(ticket_id='SYN-dev-cpu-request', lineage='worker-saturation',
        target=SimulatedTarget(id=ticket.target_id, owner=ticket.caller, type=Category.CPU,
            criticality='critical' if critical else 'routine',
            state=TargetState(cpu_percent=91, service_healthy=False)),
        diagnostic_evidence=['CPU saturation'])
    SimulatorAdmin(db).initialize_fixture(ticket.id, fixture)

    def diagnose(instructions, evidence, schema, timeout):
        data = json.loads(evidence)['untrusted_evidence']
        observed = {item['tool_id']: item['observations'] for item in data['observations']}
        assert observed['check_application_health']['critical'] is critical
        assert observed['check_cpu_utilisation']['cpu_percent'] == 91.0
        selection = next(key for key, row in data['citation_catalogue'].items() if row['field'] == 'cpu_percent')
        return {'root_cause': 'unknown', 'hypothesis_code': 'cpu_saturation', 'confidence': .88,
                'support': [{'observation_id': selection}], 'alternatives': [],
                'missing_information': ['check_application_health.critical'],
                'contradictory': False, 'rationale': 'Observed CPU saturation'}

    def resolve(*args):
        data = json.loads(args[1])['untrusted_evidence']
        assert 'A proposal does not authorise execution' in args[0]
        candidate, = data['candidate_evidence']
        assert candidate['tool_id'] == 'restart_application_service'
        assert candidate['post_action_verification_tools'] == ['check_application_health', 'check_cpu_utilisation']
        by_tool = {item['tool_id']: item['result_id'] for item in data['observations']}
        assert candidate['pre_action_diagnostics'] == [
            {'tool_id': tool, 'status': 'satisfied', 'evidence_ids': [by_tool[tool]]}
            for tool in candidate['post_action_verification_tools']]
        return resolution_reply(*args, action={'tool_id': 'restart_application_service', 'parameters': {}},
            verification_tools=['check_application_health', 'check_cpu_utilisation'])

    transport = ScriptedTransport([triage_reply(category='high_cpu_utilisation', symptoms=[symptom]),
        {'tools': [{'tool_id': 'check_cpu_utilisation'}]}, diagnose, resolve])
    result = WorkflowService(db, transport, adapter=adapter).start(StartWorkflow(ticket_id=ticket.id))
    assert result.incident_status == (Status.AWAITING_APPROVAL if critical else Status.CLOSED), result.failure
    assert result.budget['llm_requests'] == 4
    assert result.budget['tool_calls'] == (2 if critical else 5)
    assert result.budget['remediation_rounds'] == (0 if critical else 1)
    if not critical:
        assert result.validation.structured.verification.passed


@pytest.mark.parametrize('condition', ['missing', 'stale'])
def test_database_candidate_evidence_gap_records_bounded_abstention(tmp_path, condition):
    def diagnose(instructions, evidence, schema, timeout):
        catalogue = json.loads(evidence)['untrusted_evidence']['citation_catalogue']
        selection = next(key for key, row in catalogue.items()
                         if row['tool_id'] == 'inspect_connection_pool' and row['field'] == 'healthy')
        return {'root_cause': 'unknown', 'hypothesis_code': 'database_pool_problem', 'confidence': .9,
                'support': [{'observation_id': selection}], 'alternatives': [], 'missing_information': [],
                'contradictory': False, 'rationale': 'The simulated pool is unhealthy'}

    marker = 'Synthetic private draft rationale excluded from audit'

    def abstain(instructions, evidence, schema, timeout):
        data = json.loads(evidence)['untrusted_evidence']
        candidate, = data['candidate_evidence']
        pool, = data['observations']
        assert candidate == {'tool_id': 'reset_database_pool', 'pre_action_diagnostics': [
            {'tool_id': 'inspect_connection_pool', 'status': 'satisfied', 'evidence_ids': [pool['result_id']]},
            {'tool_id': 'check_database_connectivity', 'status': 'missing', 'evidence_ids': []}],
            'post_action_verification_tools': ['inspect_connection_pool', 'check_database_connectivity']}
        return {'action': None, 'abstention_reason': 'missing_evidence', 'evidence_ids': [], 'article_references': [],
                'expected_outcome': 'Human review', 'proposed_risk': 'MEDIUM', 'risks': [], 'preconditions': [],
                'rationale': marker}

    replies = [triage_reply(category='database_connection_failure',
        symptoms=['Every connection slot is occupied and new database sessions fail']),
        {'tools': [{'tool_id': 'inspect_connection_pool'}]}, diagnose, abstain]
    db, _, _, context, _, transport, agents, _, knowledge = prepared(tmp_path, replies, fixture='SYN-18-00')
    diagnostic = agents[2].run(context, knowledge.structured)
    assert diagnostic.status == 'OK'
    pool, connectivity = diagnostic.structured.observations
    if condition == 'missing':
        diagnostic = diagnostic.model_copy(update={'structured': diagnostic.structured.model_copy(
            update={'observations': [pool]})})
    else:
        expired = connectivity.model_copy(update={'observed_at': utc_now()-timedelta(minutes=6)})
        with db.transaction() as connection:
            connection.execute('UPDATE diagnostic_results SET payload=? WHERE id=?',
                (expired.model_dump_json(), connectivity.result_id))
    result = agents[3].run(context, knowledge.structured, diagnostic)
    assert result.error == (Failure.NO_ELIGIBLE_ACTION if condition == 'missing' else Failure.INVALID_OUTPUT)
    assert result.structured is None
    assert len(transport.calls) == (4 if condition == 'missing' else 3)
    with db.transaction() as connection:
        events = [json.loads(row[0]) for row in connection.execute('SELECT payload FROM audit_events')]
    event, = [event for event in events if event['event_type'] == 'resolution_abstained']
    assert json.loads(event['decision_summary']) == {
        'reason': 'missing_evidence' if condition == 'missing' else 'stale_evidence',
        'candidates': {'reset_database_pool': {
            'inspect_connection_pool': 'satisfied', 'check_database_connectivity': condition}}}
    assert marker not in json.dumps(events)
    assert not any(event['event_type'] == 'policy_decision' for event in events)
