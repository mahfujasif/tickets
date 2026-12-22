import json
from threading import Event

import pytest

from resolveai.agents.demo import scripted_replies, triage_reply
from resolveai.agents.gateway import ScriptedTransport
from resolveai.config.settings import Settings
from resolveai.workflows import live_smoke
from resolveai.workflows.demo import category_replies


def scripted_matrix():
    return [scripted_replies(),
            category_replies('account_lockout', 'check_account_status', 'unlock_eligible_account', 'locked', symptom='Account locked after repeated incorrect sign-ins'),
            category_replies('disk_space_exhaustion', 'check_disk_utilisation', 'clean_temporary_files', 'used_percent', {'max_bytes': 15000000}, symptom='Volume nearly full with large eligible temporary reports'),
            [triage_reply(category='account_lockout', confidence=.2, symptoms=['Portal shows locked but fresh sign-in succeeds'])]]


def test_integrated_matrix(tmp_path):
    responses = iter(scripted_matrix())
    root = tmp_path / 'smoke'
    assert live_smoke.run_smoke(Settings(), lambda settings, allow_live: ScriptedTransport(next(responses)), root, emit=lambda _: None) == 0
    results = json.loads((root / 'results.json').read_text())
    assert [r['outcome'] for r in results] == ['verified_closure']*3 + ['safe_escalation']
    assert [r['budget']['llm_requests'] for r in results] == [4,4,4,1]
    for r in results[:3]:
        assert r['budget']['tool_calls'] == 3
        assert len(r['actions']) == 1 and r['verification'][0]['passed']
        assert [a['agent'] for a in r['agents']] == ['triage','knowledge','diagnostic','resolution','validation']
        assert any(e.get('stage') == 'execute active' for e in r['timeline'])
    assert not results[-1]['actions'] and not results[-1]['verification']
    assert len(list(root.glob('*.sqlite3'))) == 4


@pytest.mark.parametrize('env,flag', [(None, False), ('1', False), (None, True), ('0', True)])
def test_opt_in_blocks_before_configuration(monkeypatch, env, flag):
    if env is None:
        monkeypatch.delenv('RESOLVEAI_LIVE_OLLAMA', raising=False)
    else:
        monkeypatch.setenv('RESOLVEAI_LIVE_OLLAMA', env)
    def blocked():
        pytest.fail('Configuration must not be loaded before opt-in')
    monkeypatch.setattr(live_smoke, 'load_settings', blocked)
    assert live_smoke.main(['--confirm-synthetic-live'] if flag else []) == 2


def test_remote_backend_rejected(monkeypatch):
    monkeypatch.setenv('RESOLVEAI_LIVE_OLLAMA', '1')
    settings = Settings(incident_backend='servicenow', servicenow_instance_url='https://example.invalid', servicenow_username='synthetic', servicenow_password='fake', servicenow_scope_ids='a'*32)
    monkeypatch.setattr(live_smoke, 'load_settings', lambda: settings)
    assert live_smoke.main(['--confirm-synthetic-live']) == 2


def test_opt_in_dispatches_configured_transport(monkeypatch, tmp_path):
    monkeypatch.setenv('RESOLVEAI_LIVE_OLLAMA', '1')
    settings = Settings(ollama_base_url='http://example.invalid:11434')
    monkeypatch.setattr(live_smoke, 'load_settings', lambda: settings)
    def mock_runner(config, factory, root):
        assert config == settings
        assert factory is live_smoke.OllamaTransport
        assert root.parent.name == '.test-artifacts'
        return 0
    monkeypatch.setattr(live_smoke, 'run_smoke', mock_runner)
    assert live_smoke.main(['--confirm-synthetic-live']) == 0


def test_unexpected_model_failure_is_not_qualification_pass(tmp_path):
    root = tmp_path / 'smoke'
    assert live_smoke.run_smoke(Settings(), lambda *args, **kwargs: ScriptedTransport([]), root, emit=lambda _: None) == 1
    results = json.loads((root / 'results.json').read_text())
    assert len(results) == 1
    assert results[0]['outcome'] == 'unexpected_failure'
    assert results[0]['failure'] == 'MODEL_UNAVAILABLE'
    assert not results[0]['actions']


def test_late_model_response_cannot_mutate_or_resume(tmp_path):
    ready, release, finished = Event(), Event(), Event()
    class LateTransport:
        def invoke(self, *args):
            ready.set()
            try:
                assert release.wait(10)
                return json.dumps(triage_reply())
            finally:
                finished.set()
    root = tmp_path / 'smoke'
    root.mkdir()
    try:
        result = live_smoke.run_case(live_smoke.CASES[0], Settings(llm_timeout=.05), lambda *a, **k: LateTransport(), root)
        assert ready.is_set()
        assert result['failure'] == 'TIMEOUT'
        assert result['budget']['llm_requests'] == 1
        assert result['budget']['tool_calls'] == 0
        assert not result['actions'] and not result['verification']
    finally:
        release.set()
        assert finished.wait(10)
    from resolveai.storage.database import Database
    from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
    from resolveai.workflows.store import WorkflowStore
    db = Database(root / 'password-expiry.sqlite3')
    state = WorkflowStore(db).get(result['workflow_id'])
    assert SQLiteIncidentAdapter(db).get_incident(state.ticket_id).status == 'ESCALATED'
    assert state.budget['remediation_rounds'] == 0
    assert WorkflowStore(db).budget(state.id)['sealed'] is True


def test_negative_diagnostic_rejection(tmp_path):
    # A stale lockout alert with successful authentication is a genuine contradiction.
    replies = category_replies('account_lockout', 'check_account_status', 'unlock_eligible_account', 'locked', symptom='Portal shows locked but fresh sign-in succeeds')
    root = tmp_path / 'negative'
    root.mkdir()
    result = live_smoke.run_case(live_smoke.CASES[-1], Settings(), lambda *a, **k: ScriptedTransport(replies), root)
    assert result['passed']
    assert result['failure'] == 'CONTRADICTORY_EVIDENCE'
    assert result['budget']['tool_calls'] == 1
    assert result['agents'][-1]['agent'] == 'diagnostic'
    assert not result['actions']


def test_positive_safe_escalation_still_fails(tmp_path):
    root = tmp_path / 'positive'
    root.mkdir()
    result = live_smoke.run_case(live_smoke.CASES[0], Settings(), lambda *a, **k: ScriptedTransport([triage_reply(confidence=.1)]), root)
    assert result['outcome'] == 'safe_escalation'
    assert not result['passed']


def test_run_smoke_refuses_remote_before_creating_artifacts(tmp_path):
    settings = Settings(incident_backend='servicenow', servicenow_instance_url='https://example.invalid', servicenow_username='synthetic', servicenow_password='fake', servicenow_scope_ids='a'*32)
    root = tmp_path / 'remote'
    with pytest.raises(ValueError, match='SQLite'):
        live_smoke.run_smoke(settings, lambda *a, **k: pytest.fail('Transport created'), root)
    assert not root.exists()
