"""Evidence-gated developer qualification without live HTTP."""
import json
import sqlite3

import pytest
import requests

from resolveai.integrations import live_smoke
from resolveai.storage.database import Database, Denied
from test_servicenow_standard import StandardTransport, standard_config


def unconfirmed(tmp_path):
    settings, scope = standard_config(tmp_path)
    return settings, scope.model_copy(update=dict(collection_verified=False, create_allowed=False, journal_readable=False))


def test_staged_proves_both_cases_and_preserves_original_scope(tmp_path):
    settings, scope = unconfirmed(tmp_path)
    transports = []

    def factory():
        transport = StandardTransport()
        transports.append(transport)
        return transport

    root = tmp_path / 'staged'
    rows = live_smoke.run_smoke(settings, scope, root, transport_factory=factory, staged=True)
    assert len(rows) == 2 and all(r['passed'] and r['exact_correlation_verified'] and r['journal_verified'] for r in rows), rows
    assert not (scope.collection_verified or scope.create_allowed or scope.journal_readable)
    manifest = json.loads((root / 'run_manifest.json').read_text())
    assert manifest['server_side_least_privilege_verified'] is False
    assert len(set(manifest['planned_requests'].values())) == 2
    assert all(sum(call[0] == 'POST' for call in transport.calls) == 1 for transport in transports)


@pytest.mark.parametrize('missing', ['lookup', 'journal'])
def test_staged_stops_without_evidence(tmp_path, missing):
    settings, scope = unconfirmed(tmp_path)

    class MissingEvidence(StandardTransport):
        def request(self, method, url, **kwargs):
            if missing == 'lookup' and method == 'GET' and url.endswith('/incident') and self.record:
                self.calls.append((method, url, kwargs))
                from test_adapters import Response
                return Response(200, [])
            if missing == 'journal' and method == 'PATCH' and 'work_notes' in kwargs['json']:
                kwargs['json'] = {}
            return super().request(method, url, **kwargs)

    transport = MissingEvidence()
    rows = live_smoke.run_smoke(settings, scope, tmp_path / missing, transport_factory=lambda: transport, staged=True)
    assert len(rows) == 1 and not rows[0]['passed']
    assert rows[0]['stage'] == ('exact_correlation_lookup' if missing == 'lookup' else 'work_note')
    assert 'journal_verified' not in rows[0] and 'workflow_id' not in rows[0]
    assert sum(call[0] == 'POST' for call in transport.calls) == 1
    assert sum(call[0] == 'PATCH' for call in transport.calls) == (missing == 'journal')


def test_normal_smoke_still_requires_gates(tmp_path):
    settings, scope = unconfirmed(tmp_path)
    with pytest.raises(Denied):
        live_smoke.run_smoke(settings, scope, tmp_path / 'normal', transport_factory=lambda: pytest.fail('Transport opened'))


def test_staged_cli_requires_isolation_confirmation(monkeypatch):
    monkeypatch.setenv('RESOLVEAI_LIVE_SERVICENOW', '1')
    monkeypatch.setattr(live_smoke, 'load_settings', lambda: pytest.fail('Configuration loaded'))
    assert live_smoke.main(['--confirm-synthetic-servicenow', '--staged']) == 2


@pytest.mark.parametrize('mismatch', [False, True])
def test_recovery_only_reads_and_confirms_original_payload(tmp_path, mismatch):
    settings, scope = unconfirmed(tmp_path)

    class ServerDefaults(StandardTransport):
        def request(self, method, url, **kwargs):
            response = super().request(method, url, **kwargs)
            if method == 'POST':
                self.record.update(category='inquiry', impact='3', priority='4')
            return response

    transport = ServerDefaults()
    root = tmp_path / 'recover'
    run = live_smoke.run_smoke(settings, scope, root, transport_factory=lambda: transport, staged=True)
    assert run[0]['error'] == 'REMOTE_MUTATION_UNCONFIRMED'
    path = root / 'verified-resolution.sqlite3'
    operation = run[0]['request_id']
    recovery_scope = scope.model_copy(update={'category_codes': {**scope.category_codes, 'unknown': 'inquiry'},
                                               'priority_codes': {**scope.priority_codes, 'P4': '4'}})
    if mismatch:
        transport.record['caller_id'] = 'e'*32
    before = len(transport.calls)
    args = (settings, recovery_scope, path, operation, transport.record['correlation_id'],
            transport.record['number'], transport.record['sys_id'])
    if mismatch:
        with pytest.raises(live_smoke.RemoteError, match='READBACK_MISMATCH'):
            live_smoke.recover_create(*args, transport=transport)
    else:
        incident = live_smoke.recover_create(*args, transport=transport)
        assert incident.remote_number == 'INC100' and incident.priority == 'P4'
    assert [call[0] for call in transport.calls[before:]] == ['GET']
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True) as db:
        status = db.execute('SELECT status FROM remote_updates WHERE operation_id=?', (operation,)).fetchone()[0]
        assert status == ('uncertain' if mismatch else 'confirmed')
        assert db.execute('SELECT count(*) FROM incident_mappings').fetchone()[0] == (0 if mismatch else 1)


@pytest.mark.parametrize('note_state', ['new', 'timed_out', 'confirmed'])
def test_continue_original_plan_without_repeating_create_or_note(tmp_path, note_state):
    settings, scope = unconfirmed(tmp_path)

    class RetainedRecord(StandardTransport):
        fail_note = note_state == 'timed_out'

        def request(self, method, url, **kwargs):
            response = super().request(method, url, **kwargs)
            if method == 'POST':
                self.record.update(category='inquiry', impact='3', priority='4')
            if self.fail_note and method == 'PATCH' and kwargs['json'].get('work_notes', '').endswith(live_smoke.PROBE_NOTE):
                self.fail_note = False
                raise requests.Timeout()
            return response

    first, second = RetainedRecord(), StandardTransport()
    root = tmp_path / 'continue'
    failed = live_smoke.run_smoke(settings, scope, root, transport_factory=lambda: first, staged=True)
    assert failed[0]['error'] == 'REMOTE_MUTATION_UNCONFIRMED'
    original_results = (root / 'results.json').read_bytes()
    original_manifest = (root / 'run_manifest.json').read_bytes()
    plan = json.loads(original_manifest)['planned_requests']
    scope = scope.model_copy(update={'category_codes': {**scope.category_codes, 'unknown': 'inquiry'},
                                     'priority_codes': {**scope.priority_codes, 'P4': '4'}})
    path = root / 'verified-resolution.sqlite3'
    incident = live_smoke.recover_create(settings, scope, path, plan['verified-resolution'], first.record['correlation_id'],
                                         first.record['number'], first.record['sys_id'], transport=first)
    if note_state == 'confirmed':
        adapter = live_smoke._StagedAdapter(settings, Database(path), scope, plan['verified-resolution'], first, allow_create=False)
        adapter.verify_exact_lookup(incident)
        adapter.verify_journal(incident)
    if note_state == 'timed_out':
        retry = live_smoke.continue_smoke(settings, scope, root, transport_factory=lambda: first)
        assert len(retry) == 1 and retry[0]['stage'] == 'work_note' and retry[0]['remote_outcome_uncertain']
        assert not (root / 'security-escalation.sqlite3').exists()
    transports = iter((first, second))
    rows = live_smoke.continue_smoke(settings, scope, root, transport_factory=lambda: next(transports))
    assert all(row['passed'] for row in rows) and len(rows) == 2, rows
    assert [row['request_id'] for row in rows] == [plan['verified-resolution'], plan['security-escalation']]
    assert sum(method == 'POST' for method, *_ in first.calls) == 1
    assert sum(method == 'POST' for method, *_ in second.calls) == 1
    assert sum(method == 'PATCH' and kwargs['json'].get('work_notes', '').endswith(live_smoke.PROBE_NOTE)
               for method, _, kwargs in first.calls) == 1
    assert (root / 'results.json').read_bytes() == original_results
    assert (root / 'run_manifest.json').read_bytes() == original_manifest
    with pytest.raises(Denied):
        live_smoke.continue_smoke(settings, scope, root, transport_factory=lambda: pytest.fail('Transport opened'))


@pytest.mark.parametrize('drift', [None, 'restart', 'category', 'impact', 'version', 'lifecycle'])
def test_resume_legacy_classification_checkpoint(tmp_path, monkeypatch, drift):
    settings, scope = unconfirmed(tmp_path)

    class ComputedPriority(StandardTransport):
        def request(self, method, url, **kwargs):
            response = super().request(method, url, **kwargs)
            if method in ('POST', 'PATCH'):
                self.record.update(priority='4', urgency='3', incident_state=self.record['state'])
                response.result.update(self.record)
            return response

    first, second = ComputedPriority(), ComputedPriority()
    root = tmp_path / 'resume-classification'
    modern_update = live_smoke.ServiceNowRESTAdapter.update_incident

    def legacy_update(adapter, ticket_id, patch, version):
        return adapter._patch(ticket_id, {'category': 'access', 'impact': '3', 'priority': '3'}, version)

    scope = scope.model_copy(update={'priority_codes': {**scope.priority_codes, 'P4': '4'}})
    # Stop at the historical create readback and recover its binding first.
    unavailable = scope.model_copy(update={'priority_codes': {'P3': '3'}})
    failed = live_smoke.run_smoke(settings, unavailable, root, transport_factory=lambda: first, staged=True)
    assert failed[0]['stage'] == 'create_and_retrieve'
    manifest = (root / 'run_manifest.json').read_bytes()
    plan = json.loads(manifest)['planned_requests']
    path = root / 'verified-resolution.sqlite3'
    live_smoke.recover_create(settings, scope, path, plan['verified-resolution'], first.record['correlation_id'],
                              first.record['number'], first.record['sys_id'], transport=first)
    monkeypatch.setattr(live_smoke.ServiceNowRESTAdapter, 'update_incident', legacy_update)
    original = live_smoke.continue_smoke(settings, scope, root, transport_factory=lambda: first)
    assert original[0]['stage'] == 'workflow' and original[0]['failure'] == 'PERSISTENCE_OR_SCOPE_FAILURE'
    original_results = (root / 'continuation-results.json').read_bytes()
    monkeypatch.setattr(live_smoke.ServiceNowRESTAdapter, 'update_incident', modern_update)
    if drift == 'category':
        first.record['category'] = 'inquiry'
    elif drift == 'impact':
        first.record['impact'] = '2'
    elif drift == 'version':
        first.record['sys_mod_count'] = '4'
    elif drift == 'lifecycle':
        first.record['incident_state'] = '6'
    before = len(first.calls)
    if drift == 'restart':
        with monkeypatch.context() as interrupted:
            def stop_before_resume(*args, **kwargs):
                raise RuntimeError('Interrupted after classification confirmation')

            interrupted.setattr(live_smoke.WorkflowService, 'resume', stop_before_resume)
            stopped = live_smoke.continue_smoke(settings, scope, root, transport_factory=lambda: first)
            assert not stopped[0]['passed'] and all(method == 'GET' for method, *_ in first.calls[before:])
    transports = iter((first, second))
    resumed = live_smoke.continue_smoke(settings, scope, root, transport_factory=lambda: next(transports))
    assert (root / 'continuation-results.json').read_bytes() == original_results
    assert (root / 'run_manifest.json').read_bytes() == manifest
    writes = [(method, kwargs['json']) for method, _, kwargs in first.calls[before:] if method != 'GET']
    with sqlite3.connect(path) as db:
        payload, = db.execute("SELECT payload FROM remote_updates WHERE json_extract(payload, '$.desired.category')='access'").fetchone()
        classification = json.loads(payload)
        checkpoint = json.loads(db.execute('SELECT payload FROM workflows').fetchone()[0])
        incident = json.loads(db.execute('SELECT payload FROM incidents').fetchone()[0])
    assert classification['attempts'] == 1 and classification['desired']['priority'] == '3'
    assert checkpoint['id'] == original[0]['workflow_id']
    if drift not in (None, 'restart'):
        assert not resumed[0]['passed'] and not writes and not second.calls
        assert classification['status'] == 'uncertain'
    else:
        assert all(row['passed'] for row in resumed), resumed
        assert resumed[0]['budget']['llm_requests'] == 4
        assert [payload['state'] for method, payload in writes if method == 'PATCH'] == ['6', '7']
        assert len(writes) == 2 and len(first.journal) == 4
        assert classification['status'] == 'confirmed' and classification['internal_priority'] == 'P3'
        assert incident['priority'] == 'P3' and first.record['priority'] == '4'
        assert resumed[1]['request_id'] == plan['security-escalation']
