"""ServiceNow smoke qualification using isolated mocked HTTP only."""
import json

import pytest
import requests

from resolveai.config.settings import Settings
from resolveai.integrations import live_smoke
from resolveai.integrations.servicenow import Scope
from resolveai.models.domain import Status
from resolveai.storage.database import Denied
from resolveai.tools.demo import load_development_fixture
from test_adapters import MockTransport


def configuration(tmp_path):
    settings = Settings(incident_backend='servicenow', servicenow_instance_url='https://example.invalid',
                        servicenow_username='synthetic', servicenow_password='fake',
                        servicenow_scope_file=tmp_path / 'scope.json')
    caller = load_development_fixture('SYN-00-00')[0].caller
    negative_caller = load_development_fixture('SYN-00-05')[0].caller
    scope = Scope(marker_field='u_scope', marker_value='SYN', correlation_field='u_request',
                  collection_verified=True, create_allowed=True, journal_readable=True,
                  state_codes={status: str(index) for index, status in enumerate(Status)},
                  category_codes={'password_reset': 'password_reset'}, severity_codes={'S3': '3'},
                  priority_codes={'P3': '3'}, resolve_fields={'close_code': 'Solved'},
                  close_fields={'close_code': 'Solved'},
                  references={caller: 'b'*32, negative_caller: 'b'*32, 'SYN-escalation': 'c'*32})
    return settings, scope


def test_full_smoke_uses_only_scoped_mocked_records(tmp_path):
    settings, scope = configuration(tmp_path)
    transports = []

    def create_transport():
        transport = MockTransport()
        transports.append(transport)
        return transport

    root = tmp_path / 'smoke'
    rows = live_smoke.run_smoke(settings, scope, root, transport_factory=create_transport)
    assert [r['passed'] for r in rows] == [True, True], rows
    assert rows[0]['verified'] and rows[0]['confirmed_lifecycle'] == ['NEW', 'IN_PROGRESS', 'RESOLVED', 'CLOSED']
    assert rows[1]['failure'] == 'SECURITY_CONCERN' and rows[1]['budget']['llm_requests'] == 0
    assert rows[1]['confirmed_lifecycle'] == ['NEW', 'IN_PROGRESS', 'ESCALATED']
    for row, transport in zip(rows, transports):
        assert sum(call[0] == 'POST' for call in transport.calls) == 1
        assert all(call[0] in {'GET', 'POST', 'PATCH'} for call in transport.calls)
        collections = [kwargs['params']['sysparm_query'] for method, url, kwargs in transport.calls
                       if method == 'GET' and url.endswith('/incident')]
        assert collections == [f"u_scope=SYN^u_request={row['request_id']}^ORDERBYsys_id"]
    assert json.loads((root / 'results.json').read_text())['mode'] == 'scripted'


def test_uncertain_note_halts_without_retry_or_second_incident(tmp_path):
    settings, scope = configuration(tmp_path)
    transport = MockTransport()
    transport.failure = requests.Timeout()
    rows = live_smoke.run_smoke(settings, scope, tmp_path / 'uncertain', transport_factory=lambda: transport)
    assert len(rows) == 1 and not rows[0]['passed']
    assert rows[0]['stage'] == 'work_note' and rows[0]['remote_outcome_uncertain']
    assert sum(call[0] == 'PATCH' for call in transport.calls) == 1


def test_existing_incident_scope_rejected_before_transport(tmp_path):
    settings, scope = configuration(tmp_path)
    scope.approved_ids = {'a'*32}
    with pytest.raises(Denied):
        live_smoke.run_smoke(settings, scope, tmp_path / 'blocked', transport_factory=lambda: pytest.fail('Opened transport'))


def test_dual_live_opt_in_before_configuration(monkeypatch):
    monkeypatch.setattr(live_smoke, 'load_settings', lambda: pytest.fail('Loaded configuration before both opt-ins'))
    monkeypatch.delenv('RESOLVEAI_LIVE_SERVICENOW', raising=False)
    assert live_smoke.main(['--confirm-synthetic-servicenow']) == 2
    monkeypatch.setenv('RESOLVEAI_LIVE_SERVICENOW', '1')
    assert live_smoke.main([]) == 2
