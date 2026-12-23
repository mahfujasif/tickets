"""SQLite checkpoint storage with process-owned locks and optimistic writes."""
import json
import os
if os.name == "nt":
    import msvcrt
else:
    import fcntl
from contextlib import contextmanager
from pydantic import TypeAdapter
from resolveai.models.domain import AuditEvent, Identifier, utc_now
from resolveai.storage.database import Conflict, NotFound
from resolveai.workflows.contracts import WorkflowState


class WorkflowStore:
    def __init__(self, db):
        self.db = db
        db.initialize_tools()
        with db.transaction() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS workflows(
                id TEXT PRIMARY KEY, ticket_id TEXT UNIQUE NOT NULL REFERENCES incidents(id),
                version INTEGER NOT NULL, payload TEXT NOT NULL, budget TEXT NOT NULL)""")

    @contextmanager
    def lock(self, identifier):
        TypeAdapter(Identifier).validate_python(identifier)
        # OS-owned lock is released on exit or process death.
        path = self.db.path.parent / (self.db.path.name + "." + identifier + ".workflow.lock")
        with path.open("a+b") as handle:
            handle.seek(0)
            try:
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Conflict("Workflow already running") from None
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == "nt":
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def get(self, identifier):
        with self.db.transaction() as c:
            row = c.execute("SELECT payload,budget FROM workflows WHERE id=?", (identifier,)).fetchone()
            if not row:
                raise NotFound("Workflow unavailable")
            state = WorkflowState.model_validate_json(row["payload"])
            state.budget = self.public_budget(c, state, json.loads(row["budget"]))
            return state

    def by_ticket(self, ticket):
        with self.db.transaction() as c:
            row = c.execute("SELECT id FROM workflows WHERE ticket_id=?", (ticket,)).fetchone()
        return self.get(row["id"]) if row else None

    def create(self, state, limits):
        budget = {"llm_requests": 0, "node_visits": 0, "active_seconds": 0., "active_since": None,
                  "sealed": False, "fingerprints": [], **limits}
        with self.db.transaction() as c:
            c.execute("INSERT INTO workflows VALUES(?,?,?,?,?)", (state.id, state.ticket_id, 0, state.model_dump_json(), json.dumps(budget)))
            self.audit(c, state, "workflow_created")
        return self.get(state.id)

    def save(self, state, event):
        old = state.version
        candidate = state.model_copy(update={"version": old + 1, "updated_at": utc_now()})
        with self.db.transaction() as c:
            if c.execute("UPDATE workflows SET version=?,payload=? WHERE id=? AND version=?",
                         (candidate.version, candidate.model_dump_json(), state.id, old)).rowcount != 1:
                raise Conflict("Checkpoint version changed")
            self.audit(c, candidate, event)
        state.version, state.updated_at = candidate.version, candidate.updated_at
        return state

    def audit(self, c, state, event):
        budget = json.loads(c.execute("SELECT budget FROM workflows WHERE id=?", (state.id,)).fetchone()[0])
        summary = state.stage.value+" "+state.status.value
        if state.failure == "HIGH_RISK_INSUFFICIENT_INFORMATION":
            summary += " | " + state.escalation_summary()
        record = AuditEvent(ticket_id=state.ticket_id, correlation_id=state.correlation_id, workflow_id=state.id,
            component="workflow", event_type=event, status="failed" if state.failure else "success",
            decision_summary=summary, error=state.failure,
            action_id=state.action.action_id if state.action else None,
            approval_id=state.approval.id if state.approval else None,
            budget_consumption=self.public_budget(c, state, budget))
        c.execute("INSERT INTO audit_events(event_id,ticket_id,payload) VALUES(?,?,?)",
                  (record.event_id, state.ticket_id, record.model_dump_json()))

    @staticmethod
    def elapsed(budget):
        from datetime import datetime
        return budget["active_seconds"] + (max(0., (utc_now()-datetime.fromisoformat(budget["active_since"])).total_seconds()) if budget["active_since"] else 0.)

    def public_budget(self, c, state, budget):
        row = c.execute("SELECT calls,rounds FROM tool_runs WHERE correlation_id=?", (state.correlation_id,)).fetchone()
        return {"llm_requests": budget["llm_requests"], "node_visits": budget["node_visits"],
                "active_seconds": self.elapsed(budget), "remaining_seconds": max(0., budget["deadline"]-self.elapsed(budget)),
                "tool_calls": row["calls"], "remediation_rounds": row["rounds"]}

    @contextmanager
    def mutate_budget(self, identifier):
        with self.db.transaction() as c:
            row = c.execute("SELECT budget FROM workflows WHERE id=?", (identifier,)).fetchone()
            budget = json.loads(row["budget"])
            yield budget
            c.execute("UPDATE workflows SET budget=? WHERE id=?", (json.dumps(budget), identifier))

    def budget(self, identifier):
        with self.db.transaction() as c:
            return json.loads(c.execute("SELECT budget FROM workflows WHERE id=?", (identifier,)).fetchone()[0])

    def timeline(self, identifier):
        state = self.get(identifier)
        with self.db.transaction() as c:
            rows = c.execute("SELECT payload FROM audit_events WHERE ticket_id=? ORDER BY sequence", (state.ticket_id,)).fetchall()
        return [AuditEvent.model_validate_json(row["payload"]) for row in rows]
