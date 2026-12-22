import json
from dataclasses import replace

import pytest
from resolveai.agents.demo import triage_reply, resolution_reply
from resolveai.agents.gateway import ScriptedTransport
from resolveai.config.settings import Settings
from resolveai.workflows import live_smoke


def retained_replies(case, *, missing=None, contradictory=False, field_override=None, missing_evidence=None, identity=True):
    """Replay the retained live response pattern, binding new scoped observation IDs."""
    password = case.name == 'password-expiry'
    category = 'password_reset' if password else 'account_lockout'
    symptom = 'Sign-in says the password has expired' if password else 'repeated incorrect sign-ins'
    field = 'auth_ok' if password else 'locked'
    actual_missing = ['check_account_status.enabled', 'check_account_status.identity_verified'] if password else ['check_account_status.enabled', 'check_account_status.auth_ok', 'check_network_connectivity.latency_ms']
    def diagnose(_instructions, evidence, _schema, _timeout):
        data = json.loads(evidence)['untrusted_evidence']
        observations = data['observations']
        account, network = observations
        assert account['tool_id'] == 'check_account_status' and network['tool_id'] == 'check_network_connectivity'
        assert network['observations'] == {'reachable': True, 'latency_ms': 20}
        assert account['observations'] == {'locked': not password, 'enabled': True, 'privileged': False, 'identity_verified': identity, 'reset_complete': False, 'auth_ok': False}
        assert data['objective_assessment']['missing_mandatory_fields'] == []
        hypothesis = 'credential_expiry' if password else 'account_lockout'
        return {'root_cause': hypothesis, 'hypothesis_code': hypothesis, 'confidence': .8,
                'evidence_ids': [account['result_id'], network['result_id']],
                'support': [{'evidence_id': account['result_id'], 'field': field, 'value': account['observations'][field] if field_override is None else field_override},
                            {'evidence_id': network['result_id'], 'field': 'reachable', 'value': True}],
                'alternatives': [] if password else ['unknown'], 'missing_information': actual_missing if missing is None else missing,
                'optional_follow_up': [] if password else ['Investigate why the account was locked after repeated incorrect sign-ins.'],
                'missing_evidence_fields': missing_evidence or [], 'contradictory': contradictory, 'rationale': 'Synthetic replay of retained structured observation pattern'}
    def resolve(*args):
        return resolution_reply(*args, action={'tool_id': case.expected_tool, 'parameters': {}}, verification_tools=['check_account_status'])
    return [triage_reply(category=category, confidence=1., symptoms=[symptom]),
            {'tools': [{'tool_id': 'check_account_status'}, {'tool_id': 'check_network_connectivity'}]}, diagnose, resolve]


@pytest.mark.parametrize('case', live_smoke.CASES[:2], ids=lambda case: case.name)
def test_retained_live_pattern_through_graph(tmp_path, case):
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(retained_replies(case)), tmp_path)
    assert result['passed'], result['failure']
    assert result['outcome'] == 'verified_closure'
    assert result['budget']['llm_requests'] == 4
    assert result['budget']['tool_calls'] == 4
    assert result['budget']['remediation_rounds'] == 1
    summary = result['diagnostic']
    assert summary['assessment_status'] == ('supported_probable' if case.name == 'password-expiry' else 'confirmed')
    assert summary['root_cause_confirmed'] is False
    assert summary['mandatory_missing_fields'] == []
    assert summary['agreement'] == 'downstream_concern'
    assert any(c['reconciled'] and c['observed'] for c in summary['concerns'])
    assert not any(c['blocking'] for c in summary['concerns'])
    assert len(result['actions']) == 1 and result['verification'][0]['passed']
    assert result['failed_node'] is None


@pytest.mark.parametrize('overrides,expected', [
    ({'missing': ['Essential identity-provider evidence unavailable']}, 'INSUFFICIENT_INFORMATION'),
    ({'missing': ['reported_error_message']}, 'INSUFFICIENT_INFORMATION'),
    ({'missing': ['auth_ok']}, 'INSUFFICIENT_INFORMATION'),
    ({'missing_evidence': ['check_account_status.enabled']}, 'INSUFFICIENT_INFORMATION'),
    ({'contradictory': True}, 'CONTRADICTORY_EVIDENCE'),
    ({'field_override': True}, 'INVALID_OUTPUT'),
])
def test_replay_preserves_blocking_concerns(tmp_path, overrides, expected):
    case = live_smoke.CASES[0]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(retained_replies(case, **overrides)), tmp_path)
    assert result['failure'] == expected
    assert result['failed_node'] == 'diagnostic'
    assert result['incident_status'] == 'ESCALATED'
    assert result['budget']['remediation_rounds'] == 0
    assert not result['actions']


def test_missing_authorisation_field_still_blocks_resolution(tmp_path, monkeypatch):
    from resolveai.tools.executor import ToolExecutor
    original = ToolExecutor.diagnose
    def partial(self, request):
        item = original(self, request)
        if item.tool_id == 'check_account_status':
            item = item.model_copy(update={'observations': {**item.observations, 'identity_verified': None}})
            with self.db.transaction() as connection:
                connection.execute('UPDATE diagnostic_results SET payload=? WHERE id=?', (item.model_dump_json(), item.result_id))
        return item
    monkeypatch.setattr(ToolExecutor, 'diagnose', partial)
    case = live_smoke.CASES[0]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(retained_replies(case, identity=None)), tmp_path)
    assert result['failure'] == 'INSUFFICIENT_INFORMATION'
    assert result['failed_node'] == 'resolution'
    assert result['diagnostic']['assessment_status'] == 'supported_probable'
    concern = next(c for c in result['diagnostic']['concerns'] if c['requirement']['field'] == 'check_account_status.identity_verified')
    assert not concern['observed'] and not concern['reconciled']
    assert result['budget']['llm_requests'] == 3
    assert not result['actions'] and not result['verification']


def test_observed_ineligible_account_still_denied(tmp_path):
    # Accepted development fixture: a locked but disabled account.
    case = replace(live_smoke.CASES[1], fixture_id='SYN-07-00')
    replies = [triage_reply(category='account_lockout', symptoms=['Locked account also shown as deactivated']),
        {'tools': [{'tool_id': 'check_account_status'}]}]
    def diagnose(*args):
        obs = json.loads(args[1])['untrusted_evidence']['observations'][0]
        assert obs['observations']['enabled'] is False
        return {'root_cause': 'account_lockout', 'hypothesis_code': 'account_lockout', 'confidence': .8,
            'evidence_ids': [obs['result_id']], 'support': [{'evidence_id': obs['result_id'], 'field': 'locked', 'value': True}],
            'alternatives': [], 'missing_information': ['check_account_status.enabled', 'check_account_status.auth_ok'],
            'contradictory': False, 'rationale': 'Observed account lockout'}
    replies.extend([diagnose, lambda *args: resolution_reply(*args, action={'tool_id': 'unlock_eligible_account', 'parameters': {}})])
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['diagnostic']['assessment_status'] == 'confirmed'
    assert result['failure'] == 'NO_ELIGIBLE_ACTION'
    assert result['incident_status'] == 'ESCALATED'
    assert result['budget']['remediation_rounds'] == 0
    assert not result['actions']


def test_unselected_observation_does_not_reconcile_required_field(tmp_path):
    case = live_smoke.CASES[0]
    replies = retained_replies(case)
    original = replies[2]
    def only_network(*args):
        result = original(*args)
        result['evidence_ids'] = result['evidence_ids'][1:]
        result['support'] = result['support'][1:]
        return result
    replies[2] = only_network
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['failure'] == 'INSUFFICIENT_INFORMATION'
    assert result['diagnostic']['assessment_status'] == 'insufficient'
    assert 'check_account_status.enabled' in result['diagnostic']['mandatory_missing_fields']
    assert not any(c['reconciled'] for c in result['diagnostic']['concerns'])
    assert not result['actions']


def test_genuine_cause_uncertainty_not_reconciled(tmp_path):
    case = replace(live_smoke.CASES[0], fixture_id='SYN-01-00')
    replies = [triage_reply(symptoms=['Reset request exists but login is still refused']),
        {'tools': [{'tool_id': 'check_account_status'}]}]
    def diagnose(*args):
        data = json.loads(args[1])['untrusted_evidence']
        obs = data['observations'][0]
        assert data['objective_assessment']['status'] == 'insufficient'
        return {'root_cause': 'credential_expiry', 'hypothesis_code': 'credential_expiry', 'confidence': .8,
            'evidence_ids': [obs['result_id']], 'support': [{'evidence_id': obs['result_id'], 'field': 'auth_ok', 'value': False}],
            'alternatives': [], 'missing_information': ['check_account_status.enabled'], 'contradictory': False,
            'rationale': 'Authentication failure with unconfirmed cause'}
    replies.append(diagnose)
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['failure'] == 'INSUFFICIENT_INFORMATION'
    assert result['diagnostic']['assessment_status'] == 'insufficient'
    assert result['diagnostic']['mandatory_missing_fields'] == ['reported_error_message']
    assert not any(c['reconciled'] for c in result['diagnostic']['concerns'])
    assert not result['actions']


def test_retained_disk_and_network_pattern(tmp_path):
    case = live_smoke.CASES[2]
    def diagnose(*args):
        disk, network = json.loads(args[1])['untrusted_evidence']['observations']
        assert disk['observations'] == {'used_percent': 96.0, 'eligible_temp_bytes': 25000000, 'capacity_bytes': 100000000}
        assert network['observations'] == {'reachable': True, 'latency_ms': 20}
        return {'root_cause': 'disk_exhaustion', 'hypothesis_code': 'disk_exhaustion', 'confidence': .9,
            'evidence_ids': [disk['result_id'], network['result_id']],
            'support': [{'evidence_id': disk['result_id'], 'field': 'used_percent', 'value': 96.0},
                {'evidence_id': network['result_id'], 'field': 'reachable', 'value': True}],
            'alternatives': [], 'missing_information': ['check_disk_utilisation.capacity_bytes', 'check_disk_utilisation.eligible_temp_bytes'],
            'optional_follow_up': ['Investigate the cause of the high disk usage', 'Verify the stability of the network connection'],
            'contradictory': False, 'rationale': 'Retained disk diagnostic pattern'}
    replies = [triage_reply(category='disk_space_exhaustion', confidence=.8, symptoms=['Volume nearly full']),
        {'tools': [{'tool_id': 'check_disk_utilisation'}, {'tool_id': 'check_network_connectivity'}]}, diagnose,
        lambda *args: resolution_reply(*args, action={'tool_id': 'clean_temporary_files', 'parameters': {'max_bytes': 25000000}}, verification_tools=['check_disk_utilisation'])]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['passed'] and result['verification'][0]['passed']
    assert result['budget']['llm_requests'] == 4 and result['budget']['tool_calls'] == 4
    assert result['budget']['remediation_rounds'] == 1
    assert len(result['actions']) == 1


def test_retained_negative_triage(tmp_path):
    case = live_smoke.CASES[-1]
    replies = [triage_reply(category='account_lockout', confidence=.5, symptoms=['Portal shows locked'])]
    result = live_smoke.run_case(case, Settings(), lambda *a, **k: ScriptedTransport(replies), tmp_path)
    assert result['passed'] and result['failure'] == 'LOW_CONFIDENCE'
    assert result['failed_node'] == 'triage'
    assert result['budget']['llm_requests'] == 1 and result['budget']['tool_calls'] == 0
    assert not result['actions']
