"""Trusted application composition. Agent objects receive only narrow callables."""
from datetime import timedelta

from resolveai.agents.contracts import AgentContext
from resolveai.models.domain import utc_now
from resolveai.storage.database import Denied
from resolveai.tools.contracts import DiagnosticResult, ToolStatus
from resolveai.tools.simulator import controls, load_incident, load_target
from resolveai.tools.verification import load_action


def trusted_context(db, ticket_id, correlation_id, workflow_id):
    with db.transaction() as connection:
        incident = load_incident(connection, ticket_id)
        target = load_target(connection, incident, incident.target_id)
        run = connection.execute("SELECT ticket_id FROM tool_runs WHERE correlation_id=?", (correlation_id,)).fetchone()
        if not run or run["ticket_id"] != ticket_id:
            raise Denied("Untrusted run")
        return AgentContext(incident=incident, correlation_id=correlation_id, workflow_id=workflow_id,
            target_type=target.type, target_version=target.version,
            critical_floor=target.criticality == "critical" or controls(connection, target.id).shared)


class EvidenceReferenceDenied(Denied):
    def __init__(self, reason, index=None, allowed=None):
        super().__init__("Untrusted diagnostic evidence")
        self.details = [{"field": "persisted_observations", "reference_type": "observation", "reason": reason,
                         "index": index, "expected_type": "current scoped observation", "actual_type": "str" if index is not None else "context",
                         "in_catalogue": allowed}]


def diagnostic_reader(db):
    def read(context, identifiers):
        results = []
        with db.transaction() as connection:
            incident = load_incident(connection, context.incident.id)
            target = load_target(connection, incident, context.incident.target_id)
            if target.version != context.target_version:
                raise EvidenceReferenceDenied("stale")
            for index, identifier in enumerate(identifiers):
                row = connection.execute("SELECT payload FROM diagnostic_results WHERE id=?", (identifier,)).fetchone()
                if not row:
                    raise EvidenceReferenceDenied("unknown", index, False)
                item = DiagnosticResult.model_validate_json(row["payload"])
                if item.ticket_id != incident.id or item.target_id != target.id or item.correlation_id != context.correlation_id:
                    raise EvidenceReferenceDenied("inconsistent_scope", index, False)
                now = utc_now()
                if item.target_version != target.version or not now-timedelta(minutes=5) <= item.observed_at <= now:
                    raise EvidenceReferenceDenied("stale", index, False)
                if item.status != ToolStatus.OK:
                    raise EvidenceReferenceDenied("failed_observation", index, False)
                results.append(item)
        return results
    return read


def action_reader(db):
    def read(context, action_id):
        with db.transaction() as connection:
            incident = load_incident(connection, context.incident.id)
            target = load_target(connection, incident, context.incident.target_id)
            result = load_action(connection, action_id).result
            if (result.ticket_id != incident.id or result.target_id != target.id or result.correlation_id != context.correlation_id
                    or result.status != ToolStatus.OK or result.after_version != target.version
                    or context.target_version != target.version):
                raise Denied("Untrusted or stale action")
            return result
    return read
