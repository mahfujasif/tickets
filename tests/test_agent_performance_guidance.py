"""Development-only regressions for agent guidance and existing safety gates."""
import json

import pytest

from resolveai.agents.contracts import Diagnosis
from resolveai.agents.demo import build_case, resolution_reply, triage_reply
from resolveai.agents.evidence_assessment import assess_evidence
from resolveai.agents.gateway import Failure, ScriptedTransport
from resolveai.agents.individual import diagnostic_plan_payload, diagnosis_error, triage_payload
from resolveai.agents.prompts import DIAGNOSIS
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import Category, IncidentInput, SimulatedTarget, Status, TargetState
from resolveai.storage.database import Database
from resolveai.tools.registry import ToolRegistry
from resolveai.tools.simulator import SimulatorAdmin
from resolveai.workflows.contracts import StartWorkflow
from resolveai.workflows.service import WorkflowService
from test_hybrid_assessment import SCOPE, observation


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
        item = data['observations'][-1]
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
