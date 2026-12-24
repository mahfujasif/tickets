"""Evidence-gated developer qualification without live HTTP."""
import json

import pytest

from resolveai.integrations import live_smoke
from resolveai.storage.database import Denied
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
