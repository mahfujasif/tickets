import json

import pytest
import requests

from resolveai.config.settings import Settings
from resolveai.integrations.servicenow import RemoteError, Scope, ServiceNowRESTAdapter
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import (
    Category, IncidentFilter, IncidentInput, IncidentPatch, SimulatedTarget, Status,
    TargetState, VerificationEvidence, utc_now,
)
from resolveai.storage.database import Conflict, Database, Denied, StorageError


@pytest.fixture
def db(tmp_path):
    return Database(tmp_path / "test.sqlite3")


@pytest.fixture
def input():
    return IncidentInput(title="Demo issue", description="Synthetic description", caller="SYN-user", target_id="SYN-target")


def test_sqlite_contract(db, input):
    adapter = SQLiteIncidentAdapter(db)
    incident = adapter.create_incident(input, "request1")
    assert adapter.create_incident(input, "request1").id == incident.id
    assert adapter.get_incident(incident.id) == incident
    assert adapter.list_incidents(IncidentFilter()) == [incident]
    with pytest.raises(Denied):
        adapter.assign_incident(incident.id, "unapproved", None, 0)
    incident = adapter.assign_incident(incident.id, "SYN-service-desk", "SYN-analyst", 0)
    with pytest.raises(Conflict):
        adapter.update_incident(incident.id, IncidentPatch(title="changed"), 0)
    incident = adapter.transition(incident.id, Status.IN_PROGRESS, incident.version)
    adapter.add_work_note(incident.id, "token=secret marker", "note1")
    adapter.add_work_note(incident.id, "token=secret marker", "note1")
    with pytest.raises(Denied):
        adapter.resolve_incident(incident.id, "fake", incident.version)
    incident = adapter.escalate_incident(incident.id, "Unresolved", "SYN-escalation", incident.version)
    assert incident.status == Status.ESCALATED
    with pytest.raises(Denied):
        adapter.transition(incident.id, Status.IN_PROGRESS, incident.version)
    with db.transaction() as connection:
        assert connection.execute("SELECT COUNT(*) FROM work_notes WHERE event_id='note1'").fetchone()[0] == 1
        assert "secret marker" not in connection.execute("SELECT payload FROM work_notes WHERE event_id='note1'").fetchone()[0]
        assert connection.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] >= 5


def test_schema_and_rollback(db):
    db.initialize()
    db.initialize()
    with db.transaction() as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(StorageError):
        with db.transaction() as connection:
            connection.execute("INSERT INTO work_notes VALUES('n','missing','{}')")


class Response:
    def __init__(self, status, result):
        self.status_code = status
        self.result = result
        self.headers = {}

    def json(self):
        return {"result": self.result}


class MockTransport:
    def __init__(self):
        self.record = None
        self.calls = []
        self.failure = None

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        assert kwargs["verify"] is True
        assert kwargs["allow_redirects"] is False
        assert url.startswith("https://example.invalid/api/now/table/incident")
        if method == "POST":
            self.record = {**kwargs["json"], "sys_id": "a"*32, "number": "INC100", "sys_mod_count": "0"}
            return Response(201, self.record.copy())
        if method == "PATCH":
            self.record.update(kwargs["json"])
            self.record["sys_mod_count"] = str(int(self.record["sys_mod_count"])+1)
            if self.failure:
                raise self.failure
            return Response(200, self.record.copy())
        if url.endswith("/incident"):
            query = kwargs["params"]["sysparm_query"]
            matches = self.record and ("u_request=" not in query or
                                       f"u_request={self.record['u_request']}^" in query)
            return Response(200, [self.record.copy()] if matches else [])
        return Response(200, self.record.copy())


@pytest.fixture
def remote(db):
    transport = MockTransport()
    settings = Settings(incident_backend="servicenow", servicenow_instance_url="https://example.invalid",
                        servicenow_username="synthetic", servicenow_password="fake",
                        servicenow_scope_ids="a"*32)
    scope = Scope(approved_ids={"a"*32}, marker_field="u_scope", marker_value="SYN",
                  correlation_field="u_request", collection_verified=True, create_allowed=True,
                  journal_readable=True, state_codes={status: str(index) for index, status in enumerate(Status)},
                  references={"SYN-user": "b"*32, "SYN-escalation": "c"*32, "SYN-analyst": "d"*32})
    return ServiceNowRESTAdapter(settings, db, scope, transport), transport


def test_remote_contract(remote, input):
    adapter, transport = remote
    incident = adapter.create_incident(input, "remote1")
    assert adapter.create_incident(input, "remote1").id == incident.id
    assert sum(call[0] == "POST" for call in transport.calls) == 1
    assert adapter.get_incident(incident.id).id == incident.id
    assert len(adapter.list_incidents(IncidentFilter())) == 1
    incident = adapter.update_incident(incident.id, IncidentPatch(title="Updated"), incident.version)
    assert incident.title == "Updated"
    incident = adapter.assign_incident(incident.id, "SYN-escalation", "SYN-analyst", incident.version)
    incident = adapter.transition(incident.id, Status.IN_PROGRESS, incident.version)
    incident = adapter.add_work_note(incident.id, "Demo note", "note1")
    adapter.add_work_note(incident.id, "Demo note", "note1")
    assert sum(call[0] == "PATCH" and call[2]["json"].get("work_notes") == "[note1] Demo note"
               for call in transport.calls) == 1
    with pytest.raises(Denied):
        adapter.resolve_incident(incident.id, "fake", incident.version)
    incident = adapter.escalate_incident(incident.id, "Escalated", "SYN-escalation", incident.version)
    assert incident.status == Status.ESCALATED


def test_remote_timeout_reconcile(remote, input, db):
    adapter, transport = remote
    incident = adapter.create_incident(input, "remote2")
    transport.failure = requests.Timeout()
    with pytest.raises(RemoteError):
        adapter.update_incident(incident.id, IncidentPatch(title="Remote changed"), incident.version)
    with db.transaction() as connection:
        operation = connection.execute("SELECT operation_id FROM remote_updates WHERE status='uncertain'").fetchone()[0]
    assert adapter.reconcile(operation).title == "Remote changed"
    assert sum(call[0] == "PATCH" for call in transport.calls) == 1


def test_remote_conflict_and_scope(remote, input):
    adapter, transport = remote
    with pytest.raises(Denied):
        adapter.register_incident("f"*32, input)
    assert not transport.calls
    incident = adapter.create_incident(input, "remote3")
    transport.record["sys_mod_count"] = "99"
    with pytest.raises(Conflict):
        adapter.update_incident(incident.id, IncidentPatch(title="No"), incident.version)
    assert not any(call[0] == "PATCH" for call in transport.calls)


def test_trusted_fixture_closure(db, input):
    adapter = SQLiteIncidentAdapter(db, verification_enabled=True)
    incident = adapter.create_incident(input, "verified")
    incident = adapter.transition(incident.id, Status.IN_PROGRESS, incident.version)
    with pytest.raises(Denied):
        adapter.resolve_incident(incident.id, "missing", incident.version)
    target = SimulatedTarget(id=input.target_id, type=Category.VPN, owner=input.caller, state=TargetState())
    evidence = VerificationEvidence(id="verified-evidence", incident_id=incident.id, target_id=target.id,
                                    target_version=0, predicate_id="vpn-connected", observed_at=utc_now(), passed=True)
    with db.transaction() as connection:
        connection.execute("INSERT INTO simulated_targets VALUES(?,?,?)", (target.id, target.version, target.model_dump_json()))
        connection.execute("INSERT INTO verification_evidence VALUES(?,?,?,?)",
                           (evidence.id, incident.id, target.id, evidence.model_dump_json()))
    incident = adapter.resolve_incident(incident.id, evidence.id, incident.version)
    assert incident.status == Status.RESOLVED
    incident = adapter.close_incident(incident.id, evidence.id, incident.version)
    assert incident.status == Status.CLOSED


@pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422, 429, 500, 302])
def test_http_error_handling(remote, status):
    adapter, transport = remote
    calls = []

    def fail(method, url, **kwargs):
        calls.append(method)
        return Response(status, {})

    transport.request = fail
    with pytest.raises(RemoteError, match=f"HTTP_{status}"):
        adapter._request("GET", "a"*32)
    assert len(calls) == (2 if status in (429, 500) else 1)


@pytest.mark.parametrize("failure", [requests.Timeout(), requests.exceptions.SSLError()])
def test_transport_errors(remote, failure):
    adapter, transport = remote
    def fail(*args, **kwargs):
        raise failure
    transport.request = fail
    with pytest.raises(RemoteError):
        adapter._request("GET", "a"*32)


def test_invalid_response_and_query(remote):
    adapter, transport = remote
    transport.request = lambda *args, **kwargs: Response(200, [])
    with pytest.raises(RemoteError, match="INVALID_RESPONSE"):
        adapter._request("GET", "a"*32)
    with pytest.raises(Denied):
        adapter._request("GET", "../outside")
    adapter.scope.marker_value = "SYN^OR"
    with pytest.raises(Denied):
        adapter.scope.validate_scope()


def test_collection_disabled(remote, input):
    adapter, transport = remote
    adapter.scope.collection_verified = False
    with pytest.raises(Denied):
        adapter.create_incident(input, "disabled")
    with pytest.raises(Denied):
        adapter.list_incidents(IncidentFilter())
    assert not transport.calls


def test_sqlite_pagination(db, input):
    adapter = SQLiteIncidentAdapter(db)
    for i in range(3):
        adapter.create_incident(input, f"page{i}")
    first = adapter.list_incidents(IncidentFilter(page_size=2))
    second = adapter.list_incidents(IncidentFilter(page_size=2, page=2))
    assert len(first) == 2 and len(second) == 1
    assert {record.id for record in first}.isdisjoint({record.id for record in second})
    assert adapter.list_incidents(IncidentFilter(status=Status.CLOSED)) == []


def test_remote_trusted_fixture_closure(remote, input, db):
    adapter, transport = remote
    adapter.local.verification_enabled = True
    adapter.scope.resolve_fields = {"close_code": "synthetic", "close_notes": "Verified simulation"}
    adapter.scope.close_fields = {"close_code": "synthetic"}
    incident = adapter.create_incident(input, "remote-verified")
    incident = adapter.transition(incident.id, Status.IN_PROGRESS, incident.version)
    with pytest.raises(Denied):
        adapter.resolve_incident(incident.id, "missing", incident.version)
    target = SimulatedTarget(id=input.target_id, type=Category.VPN, owner=input.caller, state=TargetState())
    evidence = VerificationEvidence(id="remote-evidence", incident_id=incident.id, target_id=target.id,
                                    target_version=0, predicate_id="vpn-connected", observed_at=utc_now(), passed=True)
    with db.transaction() as connection:
        connection.execute("INSERT INTO simulated_targets VALUES(?,?,?)", (target.id, target.version, target.model_dump_json()))
        connection.execute("INSERT INTO verification_evidence VALUES(?,?,?,?)",
                           (evidence.id, incident.id, target.id, evidence.model_dump_json()))
    incident = adapter.resolve_incident(incident.id, evidence.id, incident.version)
    assert incident.status == Status.RESOLVED
    incident = adapter.close_incident(incident.id, evidence.id, incident.version)
    assert incident.status == Status.CLOSED
    assert transport.record["state"] == adapter.scope.state_codes[Status.CLOSED]


def test_no_backend_failover(remote, input, db):
    adapter, transport = remote
    incident = adapter.create_incident(input, "no-failover")
    transport.failure = requests.Timeout()
    with pytest.raises(RemoteError):
        adapter.update_incident(incident.id, IncidentPatch(title="Uncertain"), incident.version)
    assert SQLiteIncidentAdapter(db).list_incidents(IncidentFilter()) == []


def test_unexpected_remote_closure_not_confirmed(remote, input, db):
    adapter, transport = remote
    incident = adapter.create_incident(input, "unexpected-close")
    original = transport.request

    def changed(method, url, **kwargs):
        response = original(method, url, **kwargs)
        if method == "PATCH":
            transport.record["state"] = adapter.scope.state_codes[Status.CLOSED]
        return response

    transport.request = changed
    with pytest.raises(RemoteError):
        adapter.update_incident(incident.id, IncidentPatch(title="Update"), incident.version)
    with db.transaction() as connection:
        row = connection.execute("SELECT status FROM incidents WHERE id=?", (incident.id,)).fetchone()
        assert row["status"] == Status.NEW
        update = connection.execute("SELECT operation_id FROM remote_updates WHERE status='uncertain'").fetchone()
    with pytest.raises(RemoteError):
        adapter.reconcile(update[0])


def test_forbidden_http_operations(remote):
    adapter, transport = remote
    with pytest.raises(Denied):
        adapter._request("DELETE", "a"*32)
    with pytest.raises(Denied):
        adapter._request("PATCH", "a"*32, payload={"sys_id": "b"*32})
    assert not transport.calls


def test_mutated_scope_filter_rejected(remote):
    adapter, transport = remote
    adapter.scope.state_codes[Status.NEW] = "1^OR"
    with pytest.raises(Denied):
        adapter.list_incidents(IncidentFilter(status=Status.NEW))
    assert not transport.calls


def test_empty_assignment_allowlist(db, input):
    adapter = SQLiteIncidentAdapter(db, groups=set(), identities=set())
    incident = adapter.create_incident(input, "no-group")
    with pytest.raises(Denied):
        adapter.assign_incident(incident.id, "SYN-service-desk", None, incident.version)
