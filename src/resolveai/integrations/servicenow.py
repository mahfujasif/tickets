import hashlib
import json
import re
import time
from typing import Literal

import requests
from pydantic import Field, TypeAdapter

from resolveai.config.settings import Settings
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter, audited, request_digest
from resolveai.models.domain import (
    Backend, Category, Identifier, Incident, IncidentFilter, IncidentInput, IncidentMapping,
    IncidentPatch, Model, ReconciliationStatus, RemoteUpdate, Status, new_id, utc_now,
)
from resolveai.security.redaction import redact
from resolveai.services.incident import check_transition
from resolveai.storage.database import Conflict, Database, Denied, NotFound, StorageError


class RemoteError(StorageError):
    def __init__(self, code, uncertain=False):
        super().__init__(code)
        self.code = code
        self.uncertain = uncertain


class Scope(Model):
    mode: Literal['custom', 'standard_create_only'] = 'custom'
    approved_ids: set[str] = Field(default_factory=set)
    revoked_ids: set[str] = Field(default_factory=set)
    marker_field: str
    marker_value: str
    correlation_field: str
    collection_verified: bool = False
    create_allowed: bool = False
    journal_readable: bool = False
    state_codes: dict[Status, str]
    category_codes: dict[Category, str] = Field(default_factory=dict)
    severity_codes: dict[str, str] = Field(default_factory=dict)
    priority_codes: dict[str, str] = Field(default_factory=dict)
    references: dict[str, str] = Field(default_factory=dict)
    resolve_fields: dict[str, str] = Field(default_factory=dict)
    close_fields: dict[str, str] = Field(default_factory=dict)
    escalation_fields: dict[str, str] = Field(default_factory=dict)

    def validate_scope(self):
        if self.standard:
            if (self.marker_field, self.marker_value, self.correlation_field) != ('short_description', '[ResolveAI Synthetic]', 'correlation_id') or self.approved_ids:
                raise Denied('Invalid standard create-only scope')
            states = {Status.NEW: '1', Status.IN_PROGRESS: '2', Status.RESOLVED: '6', Status.CLOSED: '7', Status.ESCALATED: '3'}
            if self.state_codes != states:
                raise Denied('Standard lifecycle requires the approved incident state mapping')
        else:
            for field in (self.marker_field, self.correlation_field):
                if not re.fullmatch(r"u_[a-z0-9_]+", field):
                    raise Denied("Invalid scope field")
            if self.marker_field == self.correlation_field or not safe_query(self.marker_value):
                raise Denied("Invalid scope marker")
        if any(not valid_sys_id(value) for value in self.approved_ids | self.revoked_ids | set(self.references.values())):
            raise Denied("Invalid approved identifier")
        for mapping in (self.state_codes, self.category_codes, self.severity_codes, self.priority_codes):
            if any(not safe_query(value) for value in mapping.values()) or len(set(mapping.values())) != len(mapping):
                raise Denied("Ambiguous instance mapping")
        for fields in (self.resolve_fields, self.close_fields, self.escalation_fields):
            if not set(fields) <= {"close_code", "close_notes", "hold_reason"}:
                raise Denied("Unsupported lifecycle field")
        if self.standard and any(not all(fields.get(key, '').strip() for key in ('close_code', 'close_notes'))
                                 for fields in (self.resolve_fields, self.close_fields)):
            raise Denied('Resolution and closure require code and notes')

    @property
    def standard(self):
        return self.mode == 'standard_create_only'


def valid_sys_id(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value) is not None


def safe_query(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value) is not None


def owned_key(value):
    return isinstance(value, str) and re.fullmatch(r'resolveai-[0-9a-f]{32}', value) is not None


class ServiceNowRESTAdapter:
    TABLE = "/api/now/table/incident"

    def __init__(self, settings: Settings, db: Database, scope: Scope, transport=None,
                 verification_enabled=False):
        if settings.incident_backend != Backend.SERVICENOW:
            raise Denied("ServiceNow backend must be selected explicitly")
        scope.validate_scope()
        configured_ids = {value.strip() for value in settings.servicenow_scope_ids.split(",") if value.strip()}
        if configured_ids and not scope.approved_ids <= configured_ids:
            raise Denied("Scope includes identifiers outside approved configuration")
        if scope.standard and (configured_ids or verification_enabled):
            raise Denied('Standard scope requires create-only access and trusted verification')
        self.settings = settings
        self.scope = scope
        self.db = db
        self.local = SQLiteIncidentAdapter(db, verification_enabled=verification_enabled)
        self.transport = transport or requests.Session()
        if isinstance(self.transport, requests.Session):
            self.transport.trust_env = False
        self.origin = settings.servicenow_instance_url.rstrip("/")
        if transport is None and settings.servicenow_windows_trust:
            from resolveai.integrations.servicenow_tls import WindowsTrustAdapter
            self.transport.mount(self.origin + '/', WindowsTrustAdapter(self.origin))
        self.fields = {
            "sys_id", "number", "short_description", "description", "state", "sys_mod_count",
            "category", "impact", "priority", "assignment_group", "assigned_to", "caller_id",
            "work_notes", "close_code", "close_notes", "hold_reason",
            scope.marker_field, scope.correlation_field,
        }
        self.headers = {"Accept": "application/json", "Content-Type": "application/json"}
        token = settings.servicenow_token.get_secret_value()
        self.auth = None
        if token:
            self.headers["Authorization"] = "Bearer " + token
        else:
            self.auth = (settings.servicenow_username.get_secret_value(),
                         settings.servicenow_password.get_secret_value())

    def _request(self, method, sys_id=None, params=None, payload=None):
        if method not in {"GET", "POST", "PATCH"} or (method == "POST" and sys_id) or (method == "PATCH" and not sys_id):
            raise Denied("Unsupported incident operation")
        if payload is not None:
            allowed = self.fields - {"sys_id", "number", "sys_mod_count"}
            if method == "GET" or not set(payload) <= allowed:
                raise Denied("Unsupported incident fields")
            if self.scope.standard and method == 'PATCH' and ('correlation_id' in payload or
                    ('short_description' in payload and not self._marked(payload))):
                raise Denied('Ownership markers cannot be changed')
        if sys_id is not None and not valid_sys_id(sys_id):
            raise Denied("Invalid remote identifier")
        url = self.origin + self.TABLE + ("/" + sys_id if sys_id else "")
        return self._send(method, url, params, payload, collection=method == 'GET' and sys_id is None)

    def _send(self, method, url, params, payload, *, collection):
        attempts = 1 + (self.settings.servicenow_max_retries if method == "GET" else 0)
        for attempt in range(attempts):
            try:
                response = self.transport.request(
                    method, url, params=params, json=payload, headers=self.headers,
                    auth=self.auth, verify=True, allow_redirects=False,
                    timeout=self.settings.servicenow_request_timeout,
                )
            except requests.exceptions.SSLError:
                raise RemoteError("TLS_ERROR", method != "GET") from None
            except requests.RequestException:
                if attempt + 1 < attempts:
                    continue
                raise RemoteError("TRANSPORT_ERROR", method != "GET") from None
            status = response.status_code
            if (status == 429 or status >= 500) and attempt + 1 < attempts:
                retry = response.headers.get("Retry-After", "0")
                delay = float(retry) if retry.isdigit() else 0
                time.sleep(min(delay, self.settings.servicenow_request_timeout, 2))
                continue
            if status != (201 if method == "POST" else 200):
                raise RemoteError(f"HTTP_{status}", method != "GET" and (status >= 500 or status == 429 or 200 <= status < 400))
            try:
                result = response.json()["result"]
                expected_type = list if collection else dict
                if not isinstance(result, expected_type):
                    raise ValueError
                return result
            except (ValueError, KeyError, TypeError):
                raise RemoteError("INVALID_RESPONSE", method != "GET") from None

    def _snapshot(self, raw, sys_id=None):
        if not isinstance(raw, dict) or not valid_sys_id(raw.get("sys_id")):
            raise RemoteError("INVALID_ID")
        if raw["sys_id"] in self.scope.revoked_ids:
            raise Denied("Remote identifier approval revoked")
        if sys_id and raw["sys_id"] != sys_id:
            raise RemoteError("IDENTITY_MISMATCH")
        if not self._marked(raw) or (self.scope.standard and not owned_key(raw.get('correlation_id'))):
            raise Denied("Record outside synthetic scope")
        if self.scope.standard and str(raw.get('incident_state', '')) not in ('', str(raw.get('state'))):
            raise RemoteError('INCIDENT_STATE_MISMATCH')
        result = {}
        for name in self.fields:
            value = raw.get(name, "")
            if isinstance(value, dict):
                value = value.get("value", "")
            if not isinstance(value, (str, int)):
                raise RemoteError("INVALID_FIELD")
            result[name] = redact(str(value))
            if name in {"short_description", "description", "work_notes", "close_notes"}:
                for secret in (self.settings.servicenow_password, self.settings.servicenow_token):
                    if secret.get_secret_value():
                        result[name] = result[name].replace(secret.get_secret_value(), "[REDACTED]")
        if (not safe_query(result["number"]) or not result["sys_mod_count"].isdigit()
                or not result["short_description"] or len(result["short_description"]) > 160
                or not result["description"] or len(result["description"]) > 4000
                or result["state"] not in self.scope.state_codes.values()):
            raise RemoteError("MISSING_FIELD")
        return result

    def _marked(self, raw):
        marker = raw.get(self.scope.marker_field)
        return (isinstance(marker, str) and marker.startswith(self.scope.marker_value + ' ')
                if self.scope.standard else marker == self.scope.marker_value)

    def _title(self, title):
        title = redact(title)
        if self.scope.standard:
            title = self.scope.marker_value + ' ' + title
            if len(title) > 160:
                raise Denied('Title exceeds incident field limit with synthetic prefix')
        return title

    def _read(self, sys_id):
        fields = self.fields | {'incident_state'} if self.scope.standard else self.fields
        return self._snapshot(self._request("GET", sys_id, params={"sysparm_fields": ",".join(sorted(fields))}), sys_id)

    def _validate_scope(self):
        self.scope.validate_scope()
        configured = {value.strip() for value in self.settings.servicenow_scope_ids.split(",") if value.strip()}
        if configured and not self.scope.approved_ids <= configured:
            raise Denied("Scope includes identifiers outside approved configuration")
        if self.scope.standard and configured:
            raise Denied('Standard scope cannot designate existing records')

    def _mapping(self, connection, id):
        row = connection.execute("SELECT payload FROM incident_mappings WHERE incident_id=?", (id,)).fetchone()
        if not row:
            raise NotFound("Remote mapping is unavailable")
        mapping = IncidentMapping.model_validate_json(row["payload"])
        if mapping.instance_scope != self.origin or mapping.incident_id != id:
            raise Denied("Remote instance mismatch")
        self._validate_scope()
        if not self._marked(mapping.snapshot):
            raise Denied("Remote scope marker changed")
        if mapping.sys_id in self.scope.revoked_ids or (mapping.designated and mapping.sys_id not in self.scope.approved_ids):
            raise Denied("Remote identifier approval revoked")
        if not mapping.designated and not (self.scope.collection_verified and self.scope.create_allowed):
            raise Denied("Created record scope revoked")
        if self.scope.standard:
            row = connection.execute("SELECT r.payload FROM remote_updates r JOIN incidents i ON i.id=r.ticket_id "
                                     "WHERE i.id=? AND r.operation_id=i.request_id AND r.status='confirmed'", (id,)).fetchone()
            create = RemoteUpdate.model_validate_json(row['payload']) if row else None
            key = mapping.snapshot.get('correlation_id')
            if (mapping.designated or not create or create.method != 'POST' or create.attempts != 1
                    or create.instance_scope != self.origin or not owned_key(key) or create.desired.get('correlation_id') != key
                    or create.expected.get('created_sys_id') != mapping.sys_id or create.expected.get('created_number') != mapping.number
                    or mapping.snapshot.get('sys_id') != mapping.sys_id or mapping.snapshot.get('number') != mapping.number):
                raise Denied('Confirmed ownership evidence unavailable')
        return mapping

    def _incident(self, connection, id):
        row = connection.execute("SELECT payload FROM incidents WHERE id=? AND backend=?", (id, Backend.SERVICENOW)).fetchone()
        if not row:
            raise NotFound("Remote incident is unavailable")
        return Incident.model_validate_json(row["payload"])

    def _save_mapping(self, connection, incident, snapshot):
        existing = connection.execute("SELECT payload FROM incident_mappings WHERE incident_id=?", (incident.id,)).fetchone()
        designated = snapshot["sys_id"] in self.scope.approved_ids
        if existing:
            prior = self._mapping(connection, incident.id)
            if prior.sys_id != snapshot["sys_id"] or prior.number != snapshot["number"]:
                raise Conflict("Remote identity changed")
            designated = prior.designated
        mapping = IncidentMapping(incident_id=incident.id, instance_scope=self.origin,
                                  sys_id=snapshot["sys_id"], number=snapshot["number"], snapshot=snapshot,
                                  designated=designated)
        connection.execute("INSERT INTO incident_mappings VALUES(?,?,?,?) ON CONFLICT(incident_id) DO UPDATE SET payload=excluded.payload",
                           (incident.id, self.origin, mapping.sys_id, mapping.model_dump_json()))

    def _decode(self, incident, snapshot, update=None, *, journal_verified=False):
        states = {value: key for key, value in self.scope.state_codes.items()}
        if snapshot["state"] not in states:
            raise RemoteError("UNMAPPED_STATE")
        if self.scope.standard and states[snapshot['state']] == Status.ESCALATED:
            group = self.scope.references.get('SYN-escalation')
            desired = update.desired if update else {}
            escalating = desired.get('state') == snapshot['state'] and desired.get('assignment_group') == group
            note = desired.get('work_notes') if escalating else incident.escalation_reason
            if not (group and snapshot['assignment_group'] == group and note and self.scope.journal_readable
                    and ((escalating and journal_verified) or incident.status == Status.ESCALATED)):
                raise Conflict('On Hold lacks confirmed escalation evidence')
        title = snapshot['short_description'].removeprefix(self.scope.marker_value + ' ') if self.scope.standard else snapshot['short_description']
        changes = {"title": title, "description": snapshot["description"],
                   "status": states[snapshot["state"]], "remote_sys_id": snapshot["sys_id"],
                   "remote_number": snapshot["number"]}
        for field, remote, codes in (("category", "category", self.scope.category_codes),
                                      ("severity", "impact", self.scope.severity_codes),
                                      ("priority", "priority", self.scope.priority_codes)):
            reverse = {value: key for key, value in codes.items()}
            if snapshot[remote]:
                if snapshot[remote] not in reverse:
                    raise RemoteError("UNMAPPED_CLASSIFICATION")
                changes[field] = reverse[snapshot[remote]]
            else:
                changes[field] = None
        if self.scope.standard:
            requested = update.internal_priority if update else None
            changes['priority'] = requested or incident.priority or changes['priority']
        references = {value: key for key, value in self.scope.references.items()}
        for field, remote in (("assignment_group", "assignment_group"), ("assignee", "assigned_to")):
            if snapshot[remote] and snapshot[remote] not in references:
                raise RemoteError("UNMAPPED_ASSIGNMENT")
            changes[field] = references.get(snapshot[remote])
        return Incident.model_validate({**incident.model_dump(), **changes})

    @audited
    def register_incident(self, sys_id, input: IncidentInput):
        self._validate_scope()
        if sys_id not in self.scope.approved_ids or sys_id in self.scope.revoked_ids:
            raise Denied("Identifier is not designated")
        snapshot = self._read(sys_id)
        with self.db.transaction() as connection:
            row = connection.execute("SELECT incident_id FROM incident_mappings WHERE instance_scope=? AND sys_id=?",
                                     (self.origin, sys_id)).fetchone()
            if row:
                incident = self._incident(connection, row["incident_id"])
                if self._mapping(connection, incident.id).snapshot != snapshot:
                    raise Conflict("Remote snapshot changed")
                return incident
            incident = Incident(**input.model_dump(), number="REMOTE-" + new_id(), backend=Backend.SERVICENOW)
            incident = self._decode(incident, snapshot)
            if incident.status in (Status.RESOLVED, Status.CLOSED):
                raise Denied("Cannot register resolved or closed record without trusted evidence")
            self.local.insert(connection, incident, new_id())
            self._save_mapping(connection, incident, snapshot)
            self.local.audit(connection, incident.id, "remote_register")
            return incident

    def _collection(self, extra="", page=1, size=50):
        self._validate_scope()
        if not self._collection_permitted(extra, page, size):
            raise Denied("Collection scope is not verified")
        if self.scope.standard:
            key = extra.removeprefix('^correlation_id=')
            if page != 1 or size != 2 or not extra.startswith('^correlation_id=') or not owned_key(key):
                raise Denied('Only exact owned-key lookup is supported')
            query = f'correlation_id={key}^ORDERBYsys_id'
        else:
            query = f"{self.scope.marker_field}={self.scope.marker_value}" + extra + "^ORDERBYsys_id"
        result = self._request("GET", params={"sysparm_query": query, "sysparm_limit": size,
                                               "sysparm_offset": (page-1)*size,
                                               "sysparm_fields": ",".join(sorted(self.fields))})
        if len(result) > size:
            raise RemoteError("UNBOUNDED_RESPONSE")
        snapshots = [self._snapshot(item) for item in result]
        identities = [item["sys_id"] for item in snapshots]
        if identities != sorted(set(identities)):
            raise RemoteError("INVALID_PAGE_ORDER")
        for condition in extra.split("^"):
            if condition:
                field, value = condition.split("=", 1)
                if any(item.get(field) != value for item in snapshots):
                    raise RemoteError("FILTER_MISMATCH")
        return snapshots

    def _collection_permitted(self, extra, page, size):
        return self.scope.collection_verified

    def _create_permitted(self, request_id):
        return self.scope.create_allowed and self.scope.collection_verified

    def _journal_permitted(self, update):
        return self.scope.journal_readable

    def _verify_owned_journal(self, update, snapshot):
        note = update.desired['work_notes']
        marker = re.match(r'^\[[A-Za-z0-9_-]{1,100}\] ', note)
        if not marker or update.method != 'PATCH' or not self._journal_permitted(update):
            raise RemoteError('NOTE_UNCONFIRMED', True)
        with self.db.transaction() as connection:
            mapping = self._mapping(connection, update.ticket_id)
            stored = connection.execute('SELECT payload FROM remote_updates WHERE operation_id=?', (update.operation_id,)).fetchone()
            if (not stored or RemoteUpdate.model_validate_json(stored[0]) != update
                    or update.status not in ('sent', 'uncertain') or update.attempts != 1
                    or snapshot['sys_id'] != mapping.sys_id or snapshot['number'] != mapping.number
                    or snapshot['correlation_id'] != mapping.snapshot['correlation_id']):
                raise Denied('Journal lookup requires matching owned write intent')
        params = {'sysparm_query': f'element_id={mapping.sys_id}^element=work_notes^valueSTARTSWITH{marker.group()}^ORDERBYsys_id',
                  'sysparm_fields': 'sys_id,name,element,element_id,value', 'sysparm_limit': 2,
                  'sysparm_display_value': 'false', 'sysparm_exclude_reference_link': 'true'}
        try:
            rows = self._send('GET', self.origin + '/api/now/table/sys_journal_field', params, None, collection=True)
        except RemoteError as exc:
            # A failed read cannot prove that the already dispatched write failed.
            raise RemoteError(exc.code, uncertain=True) from None
        if len(rows) != 1 or not isinstance(rows[0], dict):
            raise RemoteError('NOTE_UNCONFIRMED', True)
        entry = rows[0]
        if (not valid_sys_id(entry.get('sys_id')) or entry.get('name') not in ('incident', 'task')
                or entry.get('element') != 'work_notes' or entry.get('element_id') != mapping.sys_id
                or entry.get('value') != note):
            raise RemoteError('NOTE_UNCONFIRMED', True)
        return entry['sys_id']

    @audited
    def get_incident(self, id):
        with self.db.transaction() as connection:
            incident = self._incident(connection, id)
            mapping = self._mapping(connection, id)
        snapshot = self._read(mapping.sys_id)
        if snapshot != mapping.snapshot:
            raise Conflict("Remote snapshot changed; reconciliation required")
        return self._decode(incident, snapshot)

    @audited
    def list_incidents(self, filters: IncidentFilter):
        filters = IncidentFilter.model_validate(filters.model_dump())
        extra = ""
        for value, field, codes in ((filters.status, "state", self.scope.state_codes),
                                     (filters.category, "category", self.scope.category_codes)):
            if value is not None:
                if value not in codes:
                    raise Denied("Filter mapping unavailable")
                extra += f"^{field}={codes[value]}"
        snapshots = self._collection(extra, filters.page, filters.page_size)
        with self.db.transaction() as connection:
            records = []
            for snapshot in snapshots:
                row = connection.execute("SELECT incident_id FROM incident_mappings WHERE instance_scope=? AND sys_id=?",
                                         (self.origin, snapshot["sys_id"])).fetchone()
                if not row:
                    raise Denied("Unregistered record returned")
                incident = self._incident(connection, row["incident_id"])
                if self._mapping(connection, incident.id).snapshot != snapshot:
                    raise Conflict("Remote snapshot changed; reconciliation required")
                records.append(self._decode(incident, snapshot))
            return records

    def _intent(self, connection, incident, operation_id, method, desired, expected, verification_id=None,
                internal_priority=None):
        digest = hashlib.sha256(json.dumps(desired, sort_keys=True).encode()).hexdigest()
        row = connection.execute("SELECT payload FROM remote_updates WHERE operation_id=?", (operation_id,)).fetchone()
        if row:
            prior = RemoteUpdate.model_validate_json(row["payload"])
            if prior.ticket_id != incident.id or prior.digest != digest or prior.internal_priority != internal_priority:
                raise Conflict("Remote operation id reused")
            return prior, False
        pending = connection.execute("SELECT 1 FROM remote_updates WHERE ticket_id=? AND status IN ('pending','sent','uncertain','conflict')",
                                     (incident.id,)).fetchone()
        if pending:
            raise Conflict("Remote update requires reconciliation")
        update = RemoteUpdate(operation_id=operation_id, ticket_id=incident.id, correlation_id=operation_id,
                              method=method, desired=desired, expected=expected, digest=digest, internal_priority=internal_priority,
                              verification_id=verification_id, instance_scope=self.origin if self.scope.standard else None)
        connection.execute("INSERT INTO remote_updates VALUES(?,?,?,?)",
                           (operation_id, incident.id, update.status, update.model_dump_json()))
        self.local.audit(connection, incident.id, "remote_intent", operation_id, "pending")
        return update, True

    def _record(self, update, status, error=None):
        update.status = status
        update.error = error
        update.updated_at = utc_now()
        with self.db.transaction() as connection:
            existing = connection.execute("SELECT status FROM remote_updates WHERE operation_id=?", (update.operation_id,)).fetchone()
            if existing and existing["status"] == ReconciliationStatus.CONFIRMED:
                return False
            if status == ReconciliationStatus.SENT and existing["status"] != ReconciliationStatus.PENDING:
                raise Conflict("Operation has already been dispatched")
            connection.execute("UPDATE remote_updates SET status=?,payload=? WHERE operation_id=?",
                               (status, update.model_dump_json(), update.operation_id))
            self.local.audit(connection, update.ticket_id, "remote_" + status, update.operation_id,
                             "success" if status == "confirmed" else "pending" if status in ("sent", "uncertain") else "failed",
                             error=error)
            return True

    def _confirm(self, update, snapshot, *, recovered_priority=None):
        if update.instance_scope != (self.origin if self.scope.standard else None):
            raise Denied('Remote intent scope mismatch')
        journal_id = None
        if recovered_priority is not None:
            if (not self.scope.standard or update.method != 'PATCH' or update.status != 'uncertain'
                    or update.error != 'READBACK_MISMATCH' or update.attempts != 1
                    or set(update.desired) != {'category', 'impact', 'priority'}
                    or update.desired['priority'] != self.scope.priority_codes.get(recovered_priority)
                    or snapshot['state'] != update.expected.get('state')
                    or snapshot['priority'] != update.expected.get('priority')
                    or int(snapshot['sys_mod_count']) != int(update.expected['sys_mod_count']) + 1):
                raise Conflict('Legacy classification readback requires review')
            update.internal_priority = recovered_priority
        for key, value in update.desired.items():
            if key == "work_notes":
                if self.scope.standard:
                    journal_id = self._verify_owned_journal(update, snapshot)
                elif not self._journal_permitted(update) or snapshot.get(key, "").count(value) != 1:
                    raise RemoteError("NOTE_UNCONFIRMED", True)
            elif snapshot.get(key) != value and not (key == 'priority' and recovered_priority is not None):
                raise RemoteError("READBACK_MISMATCH", True)
        with self.db.transaction() as connection:
            incident = self._incident(connection, update.ticket_id)
            stored = connection.execute("SELECT status FROM remote_updates WHERE operation_id=?",
                                        (update.operation_id,)).fetchone()
            if stored and stored["status"] == ReconciliationStatus.CONFIRMED:
                if self.scope.standard:
                    self._mapping(connection, incident.id)
                return incident
            if self.scope.standard and (not stored or stored['status'] not in ('sent', 'uncertain') or update.attempts != 1):
                raise Denied('Remote intent was not dispatched')
            if update.method == "PATCH":
                mapping = self._mapping(connection, incident.id)
                if snapshot["sys_id"] != mapping.sys_id or snapshot["number"] != mapping.number:
                    raise Conflict("Remote identity changed")
                for field, value in update.expected.items():
                    if (field not in update.desired and field not in {"sys_mod_count", "state"}
                            and not (field == 'priority' and self.scope.standard)
                            and snapshot.get(field) != value):
                        raise Conflict("Unexpected concurrent remote field change")
            decoded = self._decode(incident, snapshot, update, journal_verified=journal_id is not None)
            if decoded.status != incident.status:
                if update.desired.get("state") != snapshot["state"]:
                    raise RemoteError("UNEXPECTED_STATE_CHANGE", True)
                check_transition(incident.status, decoded.status)
                if decoded.status in (Status.RESOLVED, Status.CLOSED):
                    self.local.verify(connection, incident, update.verification_id)
                    if decoded.status == Status.CLOSED and incident.verification_id != update.verification_id:
                        raise Denied("Closure evidence mismatch")
            changes = decoded.model_dump(exclude={"id", "version"})
            if decoded.status == Status.RESOLVED and incident.status != Status.RESOLVED:
                changes.update(verification_id=update.verification_id, resolved_at=utc_now())
            if decoded.status == Status.CLOSED and incident.status != Status.CLOSED:
                changes["closed_at"] = utc_now()
            if decoded.status == Status.ESCALATED and "work_notes" in update.desired:
                changes["escalation_reason"] = update.desired["work_notes"]
            result = self.local.save(connection, incident, changes, incident.version)
            self._save_mapping(connection, result, snapshot)
            if "work_notes" in update.desired:
                self.local.note(connection, incident.id, update.desired["work_notes"],
                                update.operation_id, "status" if "state" in update.desired else "work")
                if journal_id:
                    self.local.audit(connection, incident.id, 'remote_journal_entry_verified', journal_id)
            update.status = ReconciliationStatus.CONFIRMED
            if self.scope.standard and update.method == 'POST':
                update.expected = {'created_sys_id': snapshot['sys_id'], 'created_number': snapshot['number']}
            update.updated_at = utc_now()
            connection.execute("UPDATE remote_updates SET status=?,payload=? WHERE operation_id=?",
                               (update.status, update.model_dump_json(), update.operation_id))
            self.local.audit(connection, incident.id, "remote_confirmed", update.operation_id)
            if recovered_priority is not None:
                self.local.audit(connection, incident.id, 'remote_classification_priority_reconciled', update.operation_id)
            return result

    def _dispatch(self, update, sys_id=None):
        if update.instance_scope != (self.origin if self.scope.standard else None):
            raise Denied('Remote intent scope mismatch')
        update.attempts += 1
        if not self._record(update, ReconciliationStatus.SENT):
            return self.reconcile(update.operation_id)
        try:
            raw = self._request(update.method, sys_id, payload=update.desired)
        except RemoteError as exc:
            self._record(update, ReconciliationStatus.UNCERTAIN if exc.uncertain else ReconciliationStatus.FAILED,
                         exc.code)
            raise
        try:
            snapshot = self._snapshot(raw, sys_id)
            if self.scope.standard and update.method == 'POST' and snapshot['correlation_id'] != update.desired['correlation_id']:
                raise RemoteError('CREATE_IDENTITY_MISMATCH', True)
            return self._confirm(update, self._read(snapshot["sys_id"]))
        except (RemoteError, Denied, Conflict, ValueError) as exc:
            self._record(update, ReconciliationStatus.UNCERTAIN, getattr(exc, "code", "UNCONFIRMED"))
            raise RemoteError("REMOTE_MUTATION_UNCONFIRMED", True) from None

    @audited
    def create_incident(self, input: IncidentInput, request_id):
        self._validate_scope()
        if not self._create_permitted(request_id):
            raise Denied("Creation scope is not verified")
        TypeAdapter(Identifier).validate_python(request_id)
        if input.caller not in self.scope.references or Status.NEW not in self.scope.state_codes:
            raise Denied("Creation mappings unavailable")
        desired = {"short_description": self._title(input.title), "description": redact(input.description),
                   "caller_id": self.scope.references[input.caller], "state": self.scope.state_codes[Status.NEW]}
        if not self.scope.standard:
            desired.update({self.scope.marker_field: self.scope.marker_value, self.scope.correlation_field: request_id})
        with self.db.transaction() as connection:
            row = connection.execute("SELECT payload,request_digest FROM incidents WHERE request_id=?", (request_id,)).fetchone()
            if row:
                incident = Incident.model_validate_json(row["payload"])
                if incident.backend != Backend.SERVICENOW:
                    raise Conflict("Request belongs to another backend")
                if row["request_digest"] != request_digest(input):
                    raise Conflict("Request ID reused with a conflicting or unverified original payload")
                if self.scope.standard:
                    saved = connection.execute('SELECT payload FROM remote_updates WHERE operation_id=? AND ticket_id=?',
                                               (request_id, incident.id)).fetchone()
                    if not saved:
                        raise Conflict('Owned create intent unavailable')
                    prior = RemoteUpdate.model_validate_json(saved['payload'])
                    if prior.method != 'POST' or prior.instance_scope != self.origin or not owned_key(prior.desired.get('correlation_id')):
                        raise Conflict('Owned create intent unavailable')
                    desired['correlation_id'] = prior.desired['correlation_id']
            else:
                incident = Incident(**{**input.model_dump(), "title": redact(input.title),
                                      "description": redact(input.description)}, number="REMOTE-" + new_id(),
                                    backend=Backend.SERVICENOW)
                self.local.insert(connection, incident, request_id, request_digest(input))
                if self.scope.standard:
                    desired['correlation_id'] = 'resolveai-' + new_id().replace('-', '')
            update, fresh = self._intent(connection, incident, request_id, "POST", desired, {})
        if not fresh:
            return self.reconcile(request_id)
        try:
            existing = self._collection(f"^{self.scope.correlation_field}={desired[self.scope.correlation_field]}", size=2)
        except (RemoteError, Denied) as exc:
            if self.scope.standard and (isinstance(exc, Denied) or exc.code in ('FILTER_MISMATCH', 'INVALID_PAGE_ORDER', 'UNBOUNDED_RESPONSE', 'INVALID_ID')):
                self._record(update, ReconciliationStatus.CONFLICT, 'CREATE_LOOKUP_CONFLICT')
            raise
        if len(existing) == 1 and not self.scope.standard:
            return self._confirm(update, existing[0])
        if existing:
            self._record(update, ReconciliationStatus.CONFLICT, "DUPLICATE_REMOTE_KEY")
            raise Conflict("Multiple remote records share the request key")
        return self._dispatch(update)

    @audited
    def reconcile(self, operation_id):
        with self.db.transaction() as connection:
            row = connection.execute("SELECT payload FROM remote_updates WHERE operation_id=?", (operation_id,)).fetchone()
            if not row:
                raise NotFound("Remote operation unavailable")
            update = RemoteUpdate.model_validate_json(row["payload"])
            if update.instance_scope != (self.origin if self.scope.standard else None):
                raise Denied('Remote intent scope mismatch')
            if update.status == ReconciliationStatus.CONFIRMED:
                self._mapping(connection, update.ticket_id)
                return self._incident(connection, update.ticket_id)
            if update.status in (ReconciliationStatus.CONFLICT, ReconciliationStatus.FAILED):
                raise Conflict("Remote operation requires manual review")
            if self.scope.standard and update.status == ReconciliationStatus.PENDING:
                raise Conflict('Undispatched intent requires manual review')
            mapping = self._mapping(connection, update.ticket_id) if update.method == "PATCH" else None
        if mapping:
            snapshot = self._read(mapping.sys_id)
        else:
            key = update.desired['correlation_id'] if self.scope.standard else update.operation_id
            matches = self._collection(f"^{self.scope.correlation_field}={key}", size=2)
            if len(matches) != 1:
                raise RemoteError("CREATE_OUTCOME_UNCERTAIN", True)
            snapshot = matches[0]
        try:
            return self._confirm(update, snapshot)
        except (RemoteError, Denied, Conflict, ValueError):
            self._record(update, ReconciliationStatus.UNCERTAIN, "RECONCILIATION_UNCONFIRMED")
            raise

    def _patch(self, id, desired, expected_version, operation_id=None, verification_id=None, internal_priority=None):
        self._validate_scope()
        operation_id = operation_id or new_id()
        with self.db.transaction() as connection:
            incident = self._incident(connection, id)
            mapping = self._mapping(connection, id)
            if incident.version != expected_version:
                raise Conflict("Local version changed")
            if not desired and internal_priority is not None:
                result = self.local.save(connection, incident, {'priority': internal_priority}, expected_version)
                self.local.audit(connection, id, 'internal_priority_updated', operation_id)
                return result
            update, fresh = self._intent(connection, incident, operation_id, "PATCH", desired, mapping.snapshot,
                                         verification_id, internal_priority)
        if not fresh:
            return self.reconcile(operation_id)
        try:
            if self._read(mapping.sys_id) != mapping.snapshot:
                raise Conflict("Remote snapshot changed")
        except (RemoteError, Denied, Conflict):
            self._record(update, ReconciliationStatus.CONFLICT, "PRECONDITION_FAILED")
            raise
        return self._dispatch(update, mapping.sys_id)

    @audited
    def update_incident(self, id, patch: IncidentPatch, expected_version):
        patch = IncidentPatch.model_validate(patch.model_dump(exclude_unset=True))
        desired = {}
        internal_priority = None
        for key, value in patch.model_dump(exclude_unset=True).items():
            if value is None:
                raise Denied("Cannot clear mapped field")
            if key in ("title", "description"):
                desired["short_description" if key == "title" else key] = self._title(value) if key == 'title' else redact(value)
            else:
                remote, codes = {"category": ("category", self.scope.category_codes),
                                 "severity": ("impact", self.scope.severity_codes),
                                 "priority": ("priority", self.scope.priority_codes)}[key]
                if value not in codes:
                    raise Denied("Field mapping unavailable")
                if key == 'priority' and self.scope.standard:
                    internal_priority = value
                else:
                    desired[remote] = codes[value]
        return self._patch(id, desired, expected_version, internal_priority=internal_priority)

    @audited
    def assign_incident(self, id, group, assignee, expected_version):
        if group not in self.scope.references or (assignee and assignee not in self.scope.references):
            raise Denied("Assignment mapping unavailable")
        return self._patch(id, {"assignment_group": self.scope.references[group],
                                "assigned_to": self.scope.references[assignee] if assignee else ""}, expected_version)

    @audited
    def add_work_note(self, id, note, event_id):
        TypeAdapter(Identifier).validate_python(event_id)
        with self.db.transaction() as connection:
            incident = self._incident(connection, id)
        return self._patch(id, {"work_notes": f"[{event_id}] {redact(note)}"}, incident.version, event_id)

    def _transition(self, id, status, expected_version, verification_id=None, extra=None):
        with self.db.transaction() as connection:
            incident = self._incident(connection, id)
            check_transition(incident.status, status)
            if status in (Status.RESOLVED, Status.CLOSED):
                self.local.verify(connection, incident, verification_id)
                if status == Status.CLOSED and incident.verification_id != verification_id:
                    raise Denied("Closure evidence mismatch")
        if status not in self.scope.state_codes:
            raise Denied("State mapping unavailable")
        fields = {"state": self.scope.state_codes[status], **(extra or {})}
        if "work_notes" not in fields:
            fields["work_notes"] = f"[{new_id()}] Status changed to {status}"
        return self._patch(id, fields,
                           expected_version, verification_id=verification_id)

    @audited
    def transition(self, id, status, expected_version):
        status = Status(status)
        if status in (Status.RESOLVED, Status.CLOSED, Status.ESCALATED):
            raise Denied("Dedicated lifecycle operation required")
        return self._transition(id, status, expected_version)

    @audited
    def resolve_incident(self, id, verification_id, expected_version):
        if not self.scope.resolve_fields:
            raise Denied("Resolution mapping unavailable")
        return self._transition(id, Status.RESOLVED, expected_version, verification_id, self.scope.resolve_fields)

    @audited
    def close_incident(self, id, verification_id, expected_version):
        if not self.scope.close_fields:
            raise Denied("Closure mapping unavailable")
        return self._transition(id, Status.CLOSED, expected_version, verification_id, self.scope.close_fields)

    @audited
    def escalate_incident(self, id, reason, group, expected_version):
        if group not in self.scope.references or (self.scope.standard and group != 'SYN-escalation'):
            raise Denied("Assignment mapping unavailable")
        return self._transition(id, Status.ESCALATED, expected_version,
                                extra={**self.scope.escalation_fields, "assignment_group": self.scope.references[group],
                                       "work_notes": f"[{new_id()}] {'ResolveAI escalation: ' if self.scope.standard else ''}{redact(reason)}"})
