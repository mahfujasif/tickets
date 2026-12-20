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
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 2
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


def test_creation_digest_and_generic_update(db, input):
    adapter = SQLiteIncidentAdapter(db)
    incident = adapter.create_incident(input, "digest")
    updated = adapter.update_incident(incident.id, IncidentPatch(title="Updated", category=Category.VPN), incident.version)
    assert updated.title == "Updated" and updated.category == Category.VPN
    assert adapter.create_incident(input, "digest") == updated
    with pytest.raises(Conflict):
        adapter.create_incident(IncidentInput(**{**input.model_dump(), "title": "Conflicting"}), "digest")
    with pytest.raises(Conflict):
        adapter.update_incident(incident.id, IncidentPatch(title="Stale"), incident.version)
    with pytest.raises(ValueError):
        IncidentPatch(status=Status.CLOSED)


EXPECTED_TRANSITIONS = {
    "NEW": {"IN_PROGRESS", "ESCALATED"},
    "IN_PROGRESS": {"AWAITING_INFO", "AWAITING_APPROVAL", "RESOLVED", "ESCALATED"},
    "AWAITING_INFO": {"IN_PROGRESS", "ESCALATED"},
    "AWAITING_APPROVAL": {"IN_PROGRESS", "ESCALATED"},
    "RESOLVED": {"CLOSED", "ESCALATED"},
    "CLOSED": set(),
    "ESCALATED": set(),
}


@pytest.mark.parametrize("current", list(Status))
@pytest.mark.parametrize("desired", list(Status))
def test_complete_transition_matrix(current, desired):
    from resolveai.services.incident import check_transition
    if desired in EXPECTED_TRANSITIONS[current]:
        check_transition(current, desired)
    else:
        with pytest.raises(Denied):
            check_transition(current, desired)


def test_transaction_rollback_and_connection_error(db, input, tmp_path):
    adapter = SQLiteIncidentAdapter(db)
    incident = adapter.create_incident(input, "rollback")
    with pytest.raises(StorageError):
        with db.transaction() as connection:
            adapter.save(connection, incident, {"title": "Should roll back"}, incident.version)
            adapter.audit(connection, incident.id, "rollback_test")
            connection.execute("INSERT INTO work_notes VALUES('bad','missing','{}')")
    assert adapter.get_incident(incident.id) == incident
    with db.transaction() as connection:
        assert not any("rollback_test" in row[0] for row in connection.execute("SELECT payload FROM audit_events"))
    with pytest.raises(StorageError):
        with Database(tmp_path / "missing" / "db.sqlite3").transaction():
            pass


def test_post_timeout_reconciliation(remote, input):
    adapter, transport = remote
    original = transport.request
    def timeout(method, url, **kwargs):
        result = original(method, url, **kwargs)
        if method == "POST":
            raise requests.Timeout()
        return result
    transport.request = timeout
    with pytest.raises(RemoteError):
        adapter.create_incident(input, "post-timeout")
    incident = adapter.create_incident(input, "post-timeout")
    assert adapter.get_incident(incident.id) == incident
    assert sum(method == "POST" for method, _, _ in transport.calls) == 1


def test_patch_timeout_without_commit(remote, input, db):
    adapter, transport = remote
    incident = adapter.create_incident(input, "not-committed")
    original = transport.request
    def timeout(method, url, **kwargs):
        if method == "PATCH":
            transport.calls.append((method, url, kwargs))
            raise requests.Timeout()
        return original(method, url, **kwargs)
    transport.request = timeout
    with pytest.raises(RemoteError):
        adapter.update_incident(incident.id, IncidentPatch(title="Never committed"), incident.version)
    with db.transaction() as connection:
        key = connection.execute("SELECT operation_id FROM remote_updates WHERE status='uncertain'").fetchone()[0]
    with pytest.raises(RemoteError):
        adapter.reconcile(key)
    assert sum(method == "PATCH" for method, _, _ in transport.calls) == 1
    assert adapter.get_incident(incident.id) == incident


def test_unreadable_journal_never_replayed(remote, input):
    adapter, transport = remote
    incident = adapter.create_incident(input, "journal")
    adapter.scope.journal_readable = False
    with pytest.raises(RemoteError):
        adapter.add_work_note(incident.id, "One note", "journal-event")
    with pytest.raises(RemoteError):
        adapter.add_work_note(incident.id, "One note", "journal-event")
    assert sum(method == "PATCH" for method, _, _ in transport.calls) == 1


def test_interrupted_intent_and_concurrent_confirmation(remote, input, db):
    from concurrent.futures import ThreadPoolExecutor
    from resolveai.models.domain import RemoteUpdate
    adapter, transport = remote
    incident = adapter.create_incident(input, "interrupted")
    with db.transaction() as connection:
        mapping = adapter._mapping(connection, incident.id)
        intent, _ = adapter._intent(connection, incident, "pending-operation", "PATCH",
                                    {"short_description": "After interruption"}, mapping.snapshot)
    with pytest.raises(RemoteError):
        adapter.reconcile(intent.operation_id)
    assert not any(method == "PATCH" for method, _, _ in transport.calls)
    transport.record["short_description"] = "After interruption"
    transport.record["sys_mod_count"] = "1"
    snapshot = adapter._read(mapping.sys_id)
    with ThreadPoolExecutor(2) as executor:
        results = list(executor.map(lambda _: adapter._confirm(RemoteUpdate.model_validate(intent.model_dump()), snapshot), range(2)))
    assert results[0] == results[1]
    assert results[0].version == incident.version + 1
    with db.transaction() as connection:
        assert sum("remote_confirmed" in row[0] and intent.operation_id in row[0]
                   for row in connection.execute("SELECT payload FROM audit_events")) == 1


def test_revoked_mapping_and_external_state(remote, input):
    adapter, transport = remote
    incident = adapter.create_incident(input, "revoked")
    adapter.scope.approved_ids.clear()
    before = len(transport.calls)
    with pytest.raises(Denied):
        adapter.get_incident(incident.id)
    assert len(transport.calls) == before
    adapter.scope.approved_ids.add("a"*32)
    transport.record["state"] = adapter.scope.state_codes[Status.CLOSED]
    with pytest.raises(Conflict):
        adapter.list_incidents(IncidentFilter())
    with pytest.raises(Conflict):
        adapter.get_incident(incident.id)


def test_remote_filter_and_identity_validation(remote, input, db):
    adapter, transport = remote
    incident = adapter.create_incident(input, "filter")
    with pytest.raises(RemoteError, match="FILTER_MISMATCH"):
        adapter.list_incidents(IncidentFilter(status=Status.CLOSED))
    with db.transaction() as connection:
        mapping = adapter._mapping(connection, incident.id)
        assert mapping.sys_id == "a"*32 and mapping.number == "INC100"
    transport.record["number"] = "INC999"
    with pytest.raises(Conflict):
        adapter.get_incident(incident.id)
    transport.record["sys_mod_count"] = "invalid"
    with pytest.raises(RemoteError):
        adapter.get_incident(incident.id)


def test_denied_audit_and_duration(db, input):
    adapter = SQLiteIncidentAdapter(db)
    incident = adapter.create_incident(input, "audit")
    with pytest.raises(Denied):
        adapter.assign_incident(incident.id, "unauthorised", None, incident.version)
    with db.transaction() as connection:
        records = [json.loads(row[0]) for row in connection.execute("SELECT payload FROM audit_events")]
    denied = [record for record in records if record["status"] == "denied"]
    assert len(denied) == 1 and denied[0]["duration_ms"] is not None
    assert denied[0]["error"] == "Denied"


def test_post_timeout_before_commit_stays_uncertain(remote, input, db):
    adapter, transport = remote
    original = transport.request
    def fail(method, url, **kwargs):
        if method == "POST":
            transport.calls.append((method, url, kwargs))
            raise requests.Timeout()
        return original(method, url, **kwargs)
    transport.request = fail
    with pytest.raises(RemoteError):
        adapter.create_incident(input, "uncommitted-post")
    with pytest.raises(RemoteError):
        adapter.create_incident(input, "uncommitted-post")
    assert sum(method == "POST" for method, _, _ in transport.calls) == 1
    with db.transaction() as connection:
        assert connection.execute("SELECT status FROM remote_updates WHERE operation_id='uncommitted-post'").fetchone()[0] == "uncertain"


def test_ambiguous_journal_and_revocation(remote, input):
    adapter, transport = remote
    incident = adapter.create_incident(input, "ambiguous-note")
    original = transport.request
    def duplicate(method, url, **kwargs):
        result = original(method, url, **kwargs)
        if method == "PATCH":
            transport.record["work_notes"] = transport.record["work_notes"] * 2
        return result
    transport.request = duplicate
    with pytest.raises(RemoteError):
        adapter.add_work_note(incident.id, "Only once", "ambiguous-note-event")
    with pytest.raises(RemoteError):
        adapter.reconcile("ambiguous-note-event")
    adapter.scope.revoked_ids.add("a"*32)
    before = len(transport.calls)
    with pytest.raises(Denied):
        adapter.get_incident(incident.id)
    assert len(transport.calls) == before


def test_remote_request_digest_and_mapping(remote, input):
    adapter, transport = remote
    incident = adapter.create_incident(input, "remote-digest")
    assert incident.remote_sys_id == "a"*32 and incident.remote_number == "INC100"
    conflicting = IncidentInput(**{**input.model_dump(), "target_id": "different-target"})
    with pytest.raises(Conflict):
        adapter.create_incident(conflicting, "remote-digest")
    assert sum(method == "POST" for method, _, _ in transport.calls) == 1


def test_remote_page_order_and_bound(remote, input):
    adapter, transport = remote
    adapter.create_incident(input, "page-order")
    row = transport.record.copy()
    transport.request = lambda *args, **kwargs: Response(200, [row, row])
    with pytest.raises(RemoteError, match="UNBOUNDED_RESPONSE"):
        adapter.list_incidents(IncidentFilter(page_size=1))
    with pytest.raises(RemoteError, match="INVALID_PAGE_ORDER"):
        adapter.list_incidents(IncidentFilter(page_size=2))


def test_remote_filtered_pagination(remote, input):
    adapter, transport = remote
    first = adapter.create_incident(input, "page-first")
    original = transport.record.copy()
    second_row = {**original, "sys_id": "e"*32, "number": "INC200", "u_request": "external-designated"}
    adapter.settings.servicenow_scope_ids = "a"*32 + "," + "e"*32
    adapter.scope.approved_ids.add("e"*32)

    def paged(method, url, **kwargs):
        assert method == "GET"
        if url.endswith("/incident"):
            params = kwargs["params"]
            assert params["sysparm_query"] == "u_scope=SYN^state=0^ORDERBYsys_id"
            start, size = params["sysparm_offset"], params["sysparm_limit"]
            return Response(200, [original, second_row][start:start+size])
        return Response(200, second_row if url.endswith("e"*32) else original)

    transport.request = paged
    second = adapter.register_incident("e"*32, input)
    assert adapter.list_incidents(IncidentFilter(status=Status.NEW, page_size=1)) == [first]
    assert adapter.list_incidents(IncidentFilter(status=Status.NEW, page_size=1, page=2)) == [second]
    assert second.remote_sys_id == "e"*32 and second.remote_number == "INC200"


def test_unrelated_remote_field_change_not_adopted(remote, input, db):
    adapter, transport = remote
    incident = adapter.create_incident(input, "concurrent-description")
    original = transport.request
    def concurrent(method, url, **kwargs):
        response = original(method, url, **kwargs)
        if method == "PATCH":
            transport.record["description"] = "Unrelated concurrent edit"
        return response
    transport.request = concurrent
    with pytest.raises(RemoteError):
        adapter.update_incident(incident.id, IncidentPatch(title="Expected title"), incident.version)
    with db.transaction() as connection:
        assert adapter._incident(connection, incident.id) == incident
        assert connection.execute("SELECT COUNT(*) FROM remote_updates WHERE status='uncertain'").fetchone()[0] == 1


def test_schema_v1_migration_preserves_existing_record(tmp_path, input):
    import sqlite3
    from resolveai.storage.database import SCHEMA
    from resolveai.models.domain import Incident
    path = tmp_path / "legacy.sqlite3"
    incident = Incident(**input.model_dump(), number="LEGACY-1")
    with sqlite3.connect(path) as connection:
        connection.executescript(SCHEMA)
        connection.execute("PRAGMA user_version=1")
        connection.execute("INSERT INTO incidents VALUES(?,?,?,?,?,?,?,?)",
                           (incident.id, incident.number, "legacy-request", incident.backend,
                            incident.version, incident.status, incident.category, incident.model_dump_json()))
    adapter = SQLiteIncidentAdapter(Database(path))
    assert adapter.get_incident(incident.id) == incident
    with pytest.raises(Conflict):
        adapter.create_incident(input, "legacy-request")
