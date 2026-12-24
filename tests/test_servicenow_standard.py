"""Offline standard-field ownership, escalation and TLS verification."""
import json
import ssl
from types import SimpleNamespace

import pytest
import requests

from resolveai.integrations import live_smoke, servicenow_tls
from resolveai.integrations.servicenow import RemoteError, ServiceNowRESTAdapter
from resolveai.models.domain import IncidentFilter, IncidentPatch, Status
from resolveai.storage.database import Conflict, Database, Denied
from resolveai.tools.demo import load_development_fixture
from test_adapters import MockTransport, Response
from test_servicenow_live_smoke import configuration


class StandardTransport(MockTransport):
    def request(self, method, url, **kwargs):
        if method == 'GET' and url.endswith('/incident'):
            self.calls.append((method, url, kwargs))
            query = kwargs['params']['sysparm_query']
            assert query.startswith('correlation_id=resolveai-') and query.endswith('^ORDERBYsys_id')
            assert kwargs['params']['sysparm_limit'] == 2
            assert kwargs['verify'] is True and kwargs['allow_redirects'] is False
            key = query.removeprefix('correlation_id=').split('^')[0]
            matches = self.record and self.record.get('correlation_id') == key
            return Response(200, [self.record.copy()] if matches else [])
        return super().request(method, url, **kwargs)


def standard_config(tmp_path):
    settings, scope = configuration(tmp_path)
    return settings, scope.model_copy(update={
        'mode': 'standard_create_only', 'marker_field': 'short_description',
        'marker_value': '[ResolveAI Synthetic]', 'correlation_field': 'correlation_id',
        'state_codes': {Status.NEW: '1', Status.IN_PROGRESS: '2', Status.ESCALATED: '3', Status.RESOLVED: '6', Status.CLOSED: '7'},
        'category_codes': {'password_reset': 'access'},
        'resolve_fields': {'close_code': 'Workaround provided', 'close_notes': 'Synthetic verification complete.'},
        'close_fields': {'close_code': 'Workaround provided', 'close_notes': 'Synthetic verification complete.'},
    })


@pytest.fixture
def owned(tmp_path):
    settings, scope = standard_config(tmp_path)
    db = Database(tmp_path / 'standard.sqlite3')
    transport = StandardTransport()
    return ServiceNowRESTAdapter(settings, db, scope, transport), transport, load_development_fixture('SYN-00-00')[0]


def test_standard_mocked_smoke(tmp_path):
    settings, scope = standard_config(tmp_path)
    rows = live_smoke.run_smoke(settings, scope, tmp_path / 'smoke', transport_factory=StandardTransport)
    assert [r['passed'] for r in rows] == [True, True], rows
    assert rows[0]['verified'] and rows[0]['confirmed_lifecycle'][-2:] == ['RESOLVED', 'CLOSED']
    assert rows[1]['confirmed_lifecycle'][-1] == 'ESCALATED' and rows[1]['budget']['tool_calls'] == 0


def test_standard_ownership_and_duplicate_note(owned):
    adapter, transport, data = owned
    incident = adapter.create_incident(data, 'SYN-request')
    key = transport.record['correlation_id']
    assert key.startswith('resolveai-') and key != 'SYN-request'
    assert adapter.create_incident(data, 'SYN-request').id == incident.id
    assert sum(method == 'POST' for method, *_ in transport.calls) == 1
    updated = adapter.update_incident(incident.id, IncidentPatch(title='New synthetic title'), incident.version)
    assert updated.title == 'New synthetic title'
    assert transport.record['short_description'] == '[ResolveAI Synthetic] New synthetic title'
    adapter.add_work_note(incident.id, 'Synthetic diagnosis', 'SYN-note')
    adapter.add_work_note(incident.id, 'Synthetic diagnosis', 'SYN-note')
    assert sum(method == 'PATCH' and kwargs['json'].get('work_notes') == '[SYN-note] Synthetic diagnosis'
               for method, _, kwargs in transport.calls) == 1
    assert transport.record['correlation_id'] == key


@pytest.mark.parametrize('change', ['marker', 'correlation', 'state', 'revoked', 'ledger'])
def test_ownership_drift_denies_mutation(owned, change):
    adapter, transport, data = owned
    incident = adapter.create_incident(data, 'SYN-request')
    if change == 'marker':
        transport.record['short_description'] = 'Unmarked title'
    elif change == 'correlation':
        transport.record['correlation_id'] = 'resolveai-' + 'e'*32
    elif change == 'state':
        transport.record['state'] = '3'
    elif change == 'revoked':
        adapter.scope.revoked_ids.add(incident.remote_sys_id)
    else:
        with adapter.db.transaction() as db:
            db.execute("DELETE FROM remote_updates WHERE operation_id='SYN-request'")
    with pytest.raises((RemoteError, Conflict, Denied)):
        adapter.transition(incident.id, Status.IN_PROGRESS, incident.version)
    assert not any(method == 'PATCH' for method, *_ in transport.calls)


def test_fresh_exact_correlation_collision_is_never_adopted(owned, monkeypatch):
    adapter, transport, data = owned
    original = adapter._collection

    def collide(*args, **kwargs):
        with adapter.db.transaction() as db:
            desired = json.loads(db.execute('SELECT payload FROM remote_updates').fetchone()[0])['desired']
        transport.record = {**desired, 'sys_id': 'a'*32, 'number': 'INC100', 'sys_mod_count': '0'}
        return original(*args, **kwargs)

    monkeypatch.setattr(adapter, '_collection', collide)
    with pytest.raises(Conflict):
        adapter.create_incident(data, 'SYN-collision')
    with pytest.raises(Conflict):
        adapter.reconcile('SYN-collision')
    assert not any(method in ('POST', 'PATCH') for method, *_ in transport.calls)
    with adapter.db.transaction() as db:
        assert db.execute('SELECT count(*) FROM incident_mappings').fetchone()[0] == 0


def test_ambiguous_post_reconciles_only_exact_owned_key(owned, monkeypatch):
    adapter, transport, data = owned
    original = transport.request

    def timeout(method, url, **kwargs):
        response = original(method, url, **kwargs)
        if method == 'POST':
            raise requests.Timeout()
        return response

    monkeypatch.setattr(transport, 'request', timeout)
    with pytest.raises(RemoteError, match='TRANSPORT_ERROR'):
        adapter.create_incident(data, 'SYN-ambiguous')
    key = transport.record['correlation_id']
    transport.record['correlation_id'] = 'resolveai-' + 'e'*32
    with pytest.raises(RemoteError, match='CREATE_OUTCOME_UNCERTAIN'):
        adapter.reconcile('SYN-ambiguous')
    transport.record['correlation_id'] = key
    incident = adapter.create_incident(data, 'SYN-ambiguous')
    assert adapter.get_incident(incident.id).id == incident.id
    assert sum(method == 'POST' for method, *_ in transport.calls) == 1


def test_on_hold_without_escalation_note_stays_unconfirmed(owned, monkeypatch):
    adapter, transport, data = owned
    incident = adapter.create_incident(data, 'SYN-request')
    incident = adapter.transition(incident.id, Status.IN_PROGRESS, incident.version)
    original = transport.request

    def drop_note(method, url, **kwargs):
        if method == 'PATCH' and kwargs['json'].get('state') == '3':
            kwargs['json'] = {k: v for k, v in kwargs['json'].items() if k != 'work_notes'}
        return original(method, url, **kwargs)

    monkeypatch.setattr(transport, 'request', drop_note)
    with pytest.raises(RemoteError, match='REMOTE_MUTATION_UNCONFIRMED'):
        adapter.escalate_incident(incident.id, 'Synthetic escalation', 'SYN-escalation', incident.version)
    assert transport.record['state'] == '3'
    with adapter.db.transaction() as db:
        assert db.execute('SELECT status FROM incidents WHERE id=?', (incident.id,)).fetchone()[0] == 'IN_PROGRESS'
        operation = db.execute("SELECT operation_id FROM remote_updates WHERE status='uncertain'").fetchone()[0]
    with pytest.raises(RemoteError, match='NOTE_UNCONFIRMED'):
        adapter.reconcile(operation)
    assert sum(method == 'PATCH' and kwargs['json'].get('state') == '3' for method, _, kwargs in transport.calls) == 1


def test_existing_records_and_unverified_closure_rejected(owned):
    adapter, transport, data = owned
    with pytest.raises(Denied):
        adapter.list_incidents(IncidentFilter())
    with pytest.raises(Denied):
        adapter.register_incident('a'*32, data)
    assert not transport.calls
    incident = adapter.create_incident(data, 'SYN-request')
    incident = adapter.transition(incident.id, Status.IN_PROGRESS, incident.version)
    with pytest.raises(Denied):
        adapter.resolve_incident(incident.id, 'SYN-fake-evidence', incident.version)
    with pytest.raises(Denied):
        adapter.close_incident(incident.id, 'SYN-fake-evidence', incident.version)
    assert not any(method == 'PATCH' and kwargs['json'].get('state') in ('6', '7')
                   for method, _, kwargs in transport.calls)


@pytest.mark.parametrize('url,verify', [('http://example.invalid/', True), ('https://other.invalid/', True),
                                       ('https://example.invalid/', False)])
def test_windows_trust_rejects_unsafe_request(url, verify, monkeypatch):
    monkeypatch.setattr(servicenow_tls, 'os', SimpleNamespace(name='nt'))
    adapter = servicenow_tls.WindowsTrustAdapter('https://example.invalid')
    request = requests.Request('GET', url).prepare()
    with pytest.raises(requests.exceptions.SSLError):
        adapter.build_connection_pool_key_attributes(request, verify)


def test_windows_trust_pool_keeps_chain_and_hostname_verification(monkeypatch):
    monkeypatch.setattr(servicenow_tls, 'os', SimpleNamespace(name='nt'))
    adapter = servicenow_tls.WindowsTrustAdapter('https://example.invalid')
    _, pool = adapter.build_connection_pool_key_attributes(requests.Request('GET', 'https://example.invalid/').prepare(), True)
    assert pool['ssl_context'].check_hostname
    assert pool['ssl_context'].verify_mode == ssl.CERT_REQUIRED
    assert pool['cert_reqs'] == 'CERT_REQUIRED'
