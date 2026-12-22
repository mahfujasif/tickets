"""Latest retained diagnostic pattern and synthetic resolution-error reproductions."""
import json

import pytest

from resolveai.agents.gateway import ScriptedTransport
from resolveai.agents.demo import resolution_reply
from resolveai.config.settings import Settings
from resolveai.workflows import live_smoke
from test_integrated_evidence_replay import retained_replies


def latest_password(*args):
    data = json.loads(args[1])['untrusted_evidence']
    account, network = data['observations']
    assert account['observations']['locked'] is False and account['observations']['auth_ok'] is False
    return {'root_cause': 'credential_expiry', 'hypothesis_code': 'credential_expiry', 'confidence': .8,
            'evidence_ids': [account['result_id'], network['result_id']], 'support': [
                {'evidence_id': account['result_id'], 'field': 'locked', 'value': False},
                {'evidence_id': network['result_id'], 'field': 'reachable', 'value': True}],
            'alternatives': [], 'missing_evidence_fields': [], 'missing_information': ['reported_error_message'],
            'optional_follow_up': [], 'contradictory': False, 'rationale': 'The password has expired and the account is locked.'}


def test_password_retained_pattern_corrective_retry(tmp_path):
    case = live_smoke.CASES[0]
    replies = retained_replies(case)
    replies.insert(2, latest_password)
    transport = ScriptedTransport(replies)
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: transport, tmp_path)
    assert result['passed'], result['failure']
    assert result['budget']['llm_requests'] == 5
    assert result['budget']['remediation_rounds'] == 1
    assert result['verification'][0]['passed']


def bad_resolution(*args):
    draft = resolution_reply(*args, action={'tool_id': 'unlock_eligible_account', 'parameters': {}})
    del draft['expected_outcome']
    return draft


def test_resolution_failure_reproduction_and_safe_details(tmp_path):
    case = live_smoke.CASES[1]
    replies = retained_replies(case)[:3] + [bad_resolution, bad_resolution]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['failure'] == 'INVALID_OUTPUT'
    assert result['failed_node'] == 'resolution'
    assert result['budget']['llm_requests'] == 5
    assert not result['actions'] and result['diagnostic']['assessment_status'] == 'confirmed'
    attempts = [event for event in result['timeline'] if event.get('template_id') == 'resolution-proposal' and event['event_type'] == 'llm_attempt']
    assert len(attempts) == 2
    assert all('expected_outcome' in event.get('validation_detail', '') for event in attempts)


def test_password_unresolved_model_concern_remains_blocking(tmp_path):
    case = live_smoke.CASES[0]
    replies = retained_replies(case)[:2] + [latest_password, latest_password]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['failure'] == 'INSUFFICIENT_INFORMATION'
    assert result['failed_node'] == 'diagnostic'
    assert result['budget']['llm_requests'] == 4
    assert result['budget']['tool_calls'] == 2
    assert not result['actions'] and not result['verification']
    assert result['diagnostic']['assessment_status'] == 'supported_probable'
    attempts = [e for e in result['timeline'] if e.get('template_id') == 'diagnostic-interpretation' and e.get('validation_detail')]
    assert len(attempts) == 2
    assert all('reported_source_and_citation_inconsistent' in e['validation_detail'] for e in attempts)


def test_genuinely_missing_report_does_not_trigger_correction(tmp_path):
    from dataclasses import replace
    from resolveai.agents.demo import triage_reply
    case = replace(live_smoke.CASES[0], fixture_id='SYN-01-00')
    replies = [triage_reply(symptoms=['Reset request exists but login is still refused']),
               {'tools': [{'tool_id': 'check_account_status'}, {'tool_id': 'check_network_connectivity'}]}, latest_password]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['failure'] == 'INSUFFICIENT_INFORMATION'
    assert result['diagnostic']['assessment_status'] == 'insufficient'
    assert result['budget']['llm_requests'] == 3
    assert not result['actions']


def test_resolution_schema_feedback_can_recover_without_relaxation(tmp_path):
    case = live_smoke.CASES[1]
    def repaired(instructions, *args):
        assert 'expected_outcome' in instructions and 'missing' in instructions
        return resolution_reply(instructions, *args, action={'tool_id': 'unlock_eligible_account', 'parameters': {}})
    replies = retained_replies(case)[:3] + [bad_resolution, repaired]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['passed'] and result['budget']['llm_requests'] == 5
    assert result['budget']['remediation_rounds'] == 1 and result['verification'][0]['passed']


def test_resolution_semantic_rejection_metadata_and_no_retry(tmp_path):
    case = live_smoke.CASES[1]
    def invalid(*args):
        return resolution_reply(*args, action={'tool_id': 'unlock_eligible_account', 'parameters': {}}, evidence_ids=['SYN-unknown-reference'])
    replies = retained_replies(case)[:3] + [invalid]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['failure'] == 'INVALID_OUTPUT'
    assert result['budget']['llm_requests'] == 4 and not result['actions']
    detail = next(e['validation_detail'] for e in result['timeline'] if e.get('validation_detail'))
    assert 'resolution_references' in detail and 'unknown' in detail
    assert 'SYN-unknown-reference' not in detail


def test_resolution_unknown_fields_and_values_redacted(tmp_path):
    case = live_smoke.CASES[1]
    def invalid(*args):
        return {**resolution_reply(*args, action={'tool_id': 'unlock_eligible_account', 'parameters': {}}),
                'SYN-unknown-key-9ce2': 'SYN-sensitive-value-9ce2'}
    replies = retained_replies(case)[:3] + [invalid, invalid]
    transport = ScriptedTransport(replies)
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: transport, tmp_path)
    assert result['failure'] == 'INVALID_OUTPUT' and not result['actions']
    details = [e['validation_detail'] for e in result['timeline'] if e.get('validation_detail')]
    assert len(details) == 2 and all('[MASKED]' in item for item in details)
    assert 'SYN-unknown-key-9ce2' not in str(details) and 'SYN-sensitive-value-9ce2' not in str(details)
    assert 'SYN-unknown-key-9ce2' not in transport.calls[-1][0]


def test_correction_respects_original_request_limit(tmp_path):
    case = live_smoke.CASES[0]
    replies = retained_replies(case)
    replies.insert(2, latest_password)
    result = live_smoke.run_case(case, Settings(max_llm_requests=3), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['failure'] == 'BUDGET_EXHAUSTED'
    assert result['budget']['llm_requests'] == 3 and not result['actions']


def test_untrusted_transport_detail_not_persisted(tmp_path):
    from resolveai.agents.gateway import Failure, TransportFailure
    case = live_smoke.CASES[1]
    replies = retained_replies(case)[:3] + [TransportFailure(Failure.INVALID_OUTPUT, detail='SYN-sensitive-error-text')]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['failure'] == 'INVALID_OUTPUT' and not result['actions']
    detail = next(e['validation_detail'] for e in result['timeline'] if e.get('validation_detail'))
    assert 'INVALID_OUTPUT' in detail and 'SYN-sensitive-error-text' not in detail
