import json
import logging

from resolveai.models.domain import AuditEvent
from resolveai.services.logging import log_event
from resolveai.storage.database import StorageError


class AgentAuditLogger:
    """Trusted sink for whitelisted gateway and agent event metadata."""
    def __init__(self, db):
        self._db = db

    def info(self, message):
        value = json.loads(message)
        event_type = value["event_type"]
        error = value.get("error") or value.get("retry_reason")
        event = AuditEvent(ticket_id=value["ticket_id"], correlation_id=value["correlation_id"],
            workflow_id=value["workflow_id"], component="agents", event_type=event_type,
            status="failed" if error else "pending" if event_type == "agent_invocation" else "success",
            decision_summary=value.get("decision_summary", event_type), error=error, agent=value.get("agent"),
            template_id=value.get("template"), template_version=value.get("version"),
            model_id=value.get("model"), disposition=value.get("disposition"),
            llm_attempt=value.get("attempt"), validation_status=value.get("validation"),
            evidence_references=value.get("evidence_references", []),
            budget_consumption=value.get("budget", {}), duration_ms=value.get("duration_ms"))
        try:
            with self._db.transaction() as connection:
                if connection.execute("SELECT 1 FROM incidents WHERE id=?", (event.ticket_id,)).fetchone():
                    connection.execute("INSERT INTO audit_events(event_id,ticket_id,payload) VALUES(?,?,?)",
                        (event.event_id, event.ticket_id, event.model_dump_json()))
                    return
        except StorageError:
            pass
        log_event(logging.getLogger("resolveai.operations"), event)
