"""Optional resolution feedback, persisted locally and scoped through the incident adapter."""
from datetime import datetime
from typing import Annotated

from pydantic import Field, StringConstraints

from resolveai.models.domain import AuditEvent, Identifier, Incident, Model, Status, utc_now
from resolveai.security.redaction import redact
from resolveai.storage.database import Conflict, Denied


class FeedbackInput(Model):
    incident_id: Identifier
    score: int = Field(strict=True, ge=1, le=5)
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)] = ''


class FeedbackRecord(FeedbackInput):
    actor: Identifier
    created_at: datetime = Field(default_factory=utc_now)


class FeedbackService:
    def __init__(self, db, adapter):
        self.db, self.adapter = db, adapter
        with db.transaction() as connection:
            connection.execute('''CREATE TABLE IF NOT EXISTS feedback (
                incident_id TEXT PRIMARY KEY REFERENCES incidents(id), payload TEXT NOT NULL)''')

    def get(self, incident_id):
        self.adapter.get_incident(incident_id)
        with self.db.transaction() as connection:
            row = connection.execute('SELECT payload FROM feedback WHERE incident_id=?', (incident_id,)).fetchone()
        return FeedbackRecord.model_validate_json(row[0]) if row else None

    def submit(self, request: FeedbackInput):
        request = FeedbackInput.model_validate(request.model_dump())
        incident = self.adapter.get_incident(request.incident_id)
        if incident.status != Status.CLOSED or not incident.verification_id:
            raise Denied('Feedback requires verified closed incident')
        comment = redact(request.comment)
        with self.db.transaction() as connection:
            row = connection.execute('SELECT payload FROM incidents WHERE id=?', (incident.id,)).fetchone()
            current = Incident.model_validate_json(row[0]) if row else None
            if not current or current.status != Status.CLOSED or current.version != incident.version or current.verification_id != incident.verification_id:
                raise Conflict('Incident changed')
            existing = connection.execute('SELECT payload FROM feedback WHERE incident_id=?', (incident.id,)).fetchone()
            if existing:
                prior = FeedbackRecord.model_validate_json(existing[0])
                if prior.score != request.score or prior.comment != comment:
                    raise Conflict('Feedback already submitted')
                return prior
            record = FeedbackRecord(incident_id=incident.id, score=request.score, comment=comment, actor=incident.caller)
            connection.execute('INSERT INTO feedback VALUES(?,?)', (incident.id, record.model_dump_json()))
            event = AuditEvent(ticket_id=incident.id, correlation_id=incident.id, component='feedback', event_type='feedback_submitted', status='success', decision_summary='Resolution feedback recorded', actor=incident.caller)
            connection.execute('INSERT INTO audit_events(event_id,ticket_id,payload) VALUES(?,?,?)', (event.event_id, incident.id, event.model_dump_json()))
            return record

    def list_visible(self, incidents):
        visible = {incident.id for incident in incidents}
        with self.db.transaction() as connection:
            return [FeedbackRecord.model_validate_json(row['payload']) for row in connection.execute('SELECT incident_id,payload FROM feedback') if row['incident_id'] in visible]
