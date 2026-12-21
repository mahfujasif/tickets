from datetime import timedelta
import hashlib
import json
import logging
from contextvars import ContextVar
from functools import wraps
from inspect import signature
from time import perf_counter

from pydantic import TypeAdapter

from resolveai.models.domain import (
    AuditEvent, Backend, Identifier, Incident, IncidentFilter, IncidentInput,
    IncidentPatch, SimulatedTarget, Status, VerificationEvidence, WorkNote, new_id, utc_now,
)
from resolveai.security.redaction import redact
from resolveai.services.incident import check_transition
from resolveai.services.logging import log_event
from resolveai.storage.database import Conflict, Database, Denied, NotFound, StorageError


operation_started = ContextVar("operation_started", default=None)


def audited(operation):
    """Persist safe failure evidence after the operation transaction has rolled back."""
    @wraps(operation)
    def wrapped(self, *args, **kwargs):
        token = operation_started.set(perf_counter())
        try:
            return operation(self, *args, **kwargs)
        except (StorageError, ValueError) as exc:
            recorded = False
            try:
                with self.db.transaction() as connection:
                    arguments = signature(operation).bind(self, *args, **kwargs).arguments
                    id = arguments.get("id")
                    if "request_id" in arguments:
                        row = connection.execute("SELECT id FROM incidents WHERE request_id=?", (arguments["request_id"],)).fetchone()
                        id = row["id"] if row else None
                    elif "operation_id" in arguments:
                        row = connection.execute("SELECT ticket_id FROM remote_updates WHERE operation_id=?", (arguments["operation_id"],)).fetchone()
                        id = row["ticket_id"] if row else None
                    if connection.execute("SELECT 1 FROM incidents WHERE id=?", (id,)).fetchone():
                        SQLiteIncidentAdapter.audit(connection, id, operation.__name__,
                            status="denied" if isinstance(exc, Denied) else "failed",
                            error=type(exc).__name__)
                        recorded = True
            except StorageError:
                pass
            if not recorded:
                logger = logging.getLogger("resolveai.operations")
                if logger.handlers:
                    log_event(logger, AuditEvent(ticket_id="unregistered", correlation_id=new_id(),
                        component="incident", event_type=operation.__name__,
                        status="denied" if isinstance(exc, Denied) else "failed",
                        decision_summary="Incident operation rejected before durable ticket audit",
                        error=type(exc).__name__, duration_ms=int((perf_counter()-operation_started.get())*1000)))
            raise
        finally:
            operation_started.reset(token)
    return wrapped


class SQLiteIncidentAdapter:
    def __init__(self, db: Database, groups=None, identities=None, verification_enabled=False):
        self.db = db
        self.groups = frozenset({"SYN-service-desk", "SYN-escalation"} if groups is None else groups)
        self.identities = frozenset({"SYN-analyst"} if identities is None else identities)
        self.verification_enabled = verification_enabled
        db.initialize()

    def _get(self, connection, id):
        row = connection.execute(
            "SELECT payload FROM incidents WHERE id=? AND backend=?", (id, Backend.SQLITE)
        ).fetchone()
        if row is None:
            raise NotFound("Incident is unavailable")
        return Incident.model_validate_json(row["payload"])

    @staticmethod
    def audit(connection, id, event, correlation=None, status="success", duration_ms=None, error=None):
        started = operation_started.get()
        if duration_ms is None and started is not None:
            duration_ms = int((perf_counter()-started)*1000)
        audit = AuditEvent(ticket_id=id, correlation_id=correlation or new_id(),
                           component="incident", event_type=event, status=status,
                           decision_summary=event, duration_ms=duration_ms, error=error)
        connection.execute("INSERT INTO audit_events(event_id,ticket_id,payload) VALUES(?,?,?)",
                           (audit.event_id, id, audit.model_dump_json()))

    @staticmethod
    def insert(connection, incident, request_id, request_digest=None):
        connection.execute(
            "INSERT INTO incidents(id,number,request_id,backend,version,status,category,payload,request_digest) VALUES(?,?,?,?,?,?,?,?,?)",
            (incident.id, incident.number, request_id, incident.backend, incident.version,
             incident.status, incident.category, incident.model_dump_json(), request_digest),
        )

    @staticmethod
    def save(connection, incident, changes, expected_version):
        if incident.version != expected_version:
            raise Conflict("Incident version changed")
        updated = Incident.model_validate({
            **incident.model_dump(), **changes, "version": incident.version + 1, "updated_at": utc_now(),
        })
        result = connection.execute(
            "UPDATE incidents SET version=?,status=?,category=?,payload=? WHERE id=? AND version=?",
            (updated.version, updated.status, updated.category, updated.model_dump_json(),
             updated.id, expected_version),
        )
        if result.rowcount != 1:
            raise Conflict("Incident version changed")
        return updated

    @staticmethod
    def note(connection, id, text, event_id, kind="work"):
        note = WorkNote(incident_id=id, text=redact(text), event_id=event_id, kind=kind)
        existing = connection.execute("SELECT payload FROM work_notes WHERE event_id=?", (event_id,)).fetchone()
        if existing:
            previous = WorkNote.model_validate_json(existing["payload"])
            if previous.incident_id != id or previous.text != note.text:
                raise Conflict("Work note key reused")
            return False
        connection.execute("INSERT INTO work_notes VALUES(?,?,?)", (event_id, id, note.model_dump_json()))
        return True

    @audited
    def create_incident(self, input: IncidentInput, request_id: str):
        started = perf_counter()
        TypeAdapter(Identifier).validate_python(request_id)
        data = IncidentInput.model_validate(input.model_dump())
        digest = request_digest(data)
        data.description = redact(data.description)
        data.title = redact(data.title)
        with self.db.transaction() as connection:
            row = connection.execute("SELECT payload,request_digest FROM incidents WHERE request_id=?", (request_id,)).fetchone()
            if row:
                previous = Incident.model_validate_json(row["payload"])
                if previous.backend != Backend.SQLITE:
                    raise Conflict("Request belongs to another backend")
                if row["request_digest"] != digest:
                    raise Conflict("Request ID reused with a conflicting or unverified original payload")
                return previous
            incident = Incident(**data.model_dump(), number="INC-" + new_id())
            self.insert(connection, incident, request_id, digest)
            self.audit(connection, incident.id, "intake", request_id, duration_ms=int((perf_counter()-started)*1000))
            return incident

    def get_incident(self, id):
        with self.db.transaction() as connection:
            return self._get(connection, id)

    @audited
    def list_incidents(self, filters: IncidentFilter):
        with self.db.transaction() as connection:
            rows = connection.execute(
                """SELECT payload FROM incidents WHERE backend=? AND (? IS NULL OR status=?)
                AND (? IS NULL OR category=?) ORDER BY number LIMIT ? OFFSET ?""",
                (Backend.SQLITE, filters.status, filters.status, filters.category, filters.category,
                 filters.page_size, (filters.page-1)*filters.page_size),
            )
            return [Incident.model_validate_json(row["payload"]) for row in rows]

    @audited
    def update_incident(self, id, patch: IncidentPatch, expected_version):
        changes = IncidentPatch.model_validate(patch.model_dump(exclude_unset=True)).model_dump(exclude_unset=True)
        for field in ("title", "description"):
            if field in changes:
                if changes[field] is None:
                    raise Denied("Required field cannot be cleared")
                changes[field] = redact(changes[field])
        with self.db.transaction() as connection:
            incident = self.save(connection, self._get(connection, id), changes, expected_version)
            self.audit(connection, id, "update")
            return incident

    def _assignment(self, group, assignee):
        if group not in self.groups or (assignee is not None and assignee not in self.identities):
            raise Denied("Unapproved synthetic assignment")

    @audited
    def assign_incident(self, id, group, assignee, expected_version):
        self._assignment(group, assignee)
        with self.db.transaction() as connection:
            incident = self.save(connection, self._get(connection, id),
                                 {"assignment_group": group, "assignee": assignee}, expected_version)
            self.audit(connection, id, "assignment")
            return incident

    @audited
    def add_work_note(self, id, note, event_id):
        with self.db.transaction() as connection:
            incident = self._get(connection, id)
            if self.note(connection, id, note, event_id):
                self.audit(connection, id, "work_note", event_id)
            return incident

    def verify(self, connection, incident, verification_id):
        # Phase 04 trusted action evidence is available to normal adapters.
        # The explicit verification_enabled flag retains the earlier controlled
        # fixture contract for existing offline tests only.
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='trusted_verifications'").fetchone():
            from resolveai.tools.verification import verify_resolution
            verify_resolution(connection, incident, verification_id)
            return
        if not self.verification_enabled:
            raise Denied("Trusted verification service is unavailable")
        row = connection.execute("SELECT payload FROM verification_evidence WHERE id=?", (verification_id,)).fetchone()
        target = connection.execute("SELECT payload FROM simulated_targets WHERE id=?", (incident.target_id,)).fetchone()
        if not row or not target:
            raise Denied("Verification evidence is unavailable")
        evidence = VerificationEvidence.model_validate_json(row["payload"])
        state = SimulatedTarget.model_validate_json(target["payload"])
        if (not evidence.passed or evidence.incident_id != incident.id or evidence.target_id != state.id
                or evidence.target_version != state.version or evidence_stale(evidence, incident)):
            raise Denied("Verification evidence is invalid or stale")

    def _transition(self, id, status, expected_version, verification_id=None, reason=None, group=None):
        with self.db.transaction() as connection:
            incident = self._get(connection, id)
            check_transition(incident.status, status)
            changes = {"status": status}
            if status in (Status.RESOLVED, Status.CLOSED):
                self.verify(connection, incident, verification_id)
                if status == Status.CLOSED and incident.verification_id != verification_id:
                    raise Denied("Closure evidence does not match resolution")
                changes.update(verification_id=verification_id)
                changes["resolved_at" if status == Status.RESOLVED else "closed_at"] = utc_now()
            if status == Status.ESCALATED:
                self._assignment(group, None)
                changes.update(escalation_reason=redact(reason), assignment_group=group, assignee=None)
            updated = self.save(connection, incident, changes, expected_version)
            self.note(connection, id, reason or f"Status changed to {status}", new_id(), "status")
            self.audit(connection, id, "status_update")
            return updated

    @audited
    def transition(self, id, status, expected_version):
        status = Status(status)
        if status in (Status.RESOLVED, Status.CLOSED, Status.ESCALATED):
            raise Denied("Use the dedicated lifecycle operation")
        return self._transition(id, status, expected_version)

    @audited
    def resolve_incident(self, id, verification_id, expected_version):
        return self._transition(id, Status.RESOLVED, expected_version, verification_id)

    @audited
    def close_incident(self, id, verification_id, expected_version):
        return self._transition(id, Status.CLOSED, expected_version, verification_id)

    @audited
    def escalate_incident(self, id, reason, group, expected_version):
        return self._transition(id, Status.ESCALATED, expected_version, reason=reason, group=group)


def evidence_stale(evidence, incident):
    now = utc_now()
    return not incident.created_at <= evidence.observed_at <= now or now - evidence.observed_at > timedelta(minutes=5)


def request_digest(input: IncidentInput):
    return hashlib.sha256(json.dumps(input.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()
