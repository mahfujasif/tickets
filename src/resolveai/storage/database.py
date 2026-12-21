import sqlite3
import logging
from contextlib import contextmanager
from pathlib import Path


class StorageError(RuntimeError):
    pass


class Conflict(StorageError):
    pass


class NotFound(StorageError):
    pass


class Denied(StorageError):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id TEXT PRIMARY KEY, number TEXT UNIQUE NOT NULL, request_id TEXT UNIQUE NOT NULL,
    backend TEXT NOT NULL, version INTEGER NOT NULL, status TEXT NOT NULL,
    category TEXT, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS incident_filter ON incidents(backend,status,category,number);
CREATE TABLE IF NOT EXISTS work_notes (
    event_id TEXT PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id), payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS simulated_targets (
    id TEXT PRIMARY KEY, version INTEGER NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL,
    ticket_id TEXT NOT NULL REFERENCES incidents(id), payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_ticket ON audit_events(ticket_id,sequence);
CREATE TABLE IF NOT EXISTS verification_evidence (
    id TEXT PRIMARY KEY, incident_id TEXT NOT NULL REFERENCES incidents(id),
    target_id TEXT NOT NULL REFERENCES simulated_targets(id), payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS incident_mappings (
    incident_id TEXT PRIMARY KEY REFERENCES incidents(id), instance_scope TEXT NOT NULL,
    sys_id TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(instance_scope,sys_id)
);
CREATE TABLE IF NOT EXISTS remote_updates (
    operation_id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES incidents(id),
    status TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS remote_pending ON remote_updates(ticket_id,status);
"""

TOOL_SCHEMA = """
CREATE TABLE IF NOT EXISTS tool_schema_version(version INTEGER PRIMARY KEY CHECK(version=1));
CREATE TABLE IF NOT EXISTS simulation_controls(
    target_id TEXT PRIMARY KEY REFERENCES simulated_targets(id), payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_runs(
    correlation_id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES incidents(id),
    actor TEXT NOT NULL, started_at TEXT NOT NULL, calls INTEGER NOT NULL DEFAULT 0,
    rounds INTEGER NOT NULL DEFAULT 0, max_calls INTEGER NOT NULL, max_rounds INTEGER NOT NULL,
    deadline_seconds REAL NOT NULL, active_ms REAL NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS one_tool_run_per_ticket ON tool_runs(ticket_id);
CREATE TABLE IF NOT EXISTS diagnostic_results(
    id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES incidents(id),
    target_id TEXT NOT NULL REFERENCES simulated_targets(id), correlation_id TEXT NOT NULL REFERENCES tool_runs(correlation_id),
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals(
    id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES incidents(id),
    action_id TEXT NOT NULL, digest TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS action_ledger(
    id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES incidents(id),
    target_id TEXT NOT NULL REFERENCES simulated_targets(id), correlation_id TEXT NOT NULL REFERENCES tool_runs(correlation_id),
    digest TEXT NOT NULL, step_key TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL,
    UNIQUE(correlation_id,step_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS action_run_step ON action_ledger(correlation_id, digest);
CREATE TABLE IF NOT EXISTS trusted_verifications(
    id TEXT PRIMARY KEY REFERENCES verification_evidence(id),
    action_id TEXT NOT NULL REFERENCES action_ledger(id), payload TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def transaction(self):
        try:
            connection = sqlite3.connect(self.path, timeout=5)
        except sqlite3.Error:
            raise StorageError("SQLite connection failed") from None
        connection.row_factory = sqlite3.Row
        events = []
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("BEGIN IMMEDIATE")
            has_audit = connection.execute("SELECT 1 FROM sqlite_master WHERE name='audit_events'").fetchone()
            sequence = connection.execute("SELECT COALESCE(MAX(sequence),0) FROM audit_events").fetchone()[0] if has_audit else 0
            yield connection
            if has_audit:
                events = connection.execute("SELECT payload FROM audit_events WHERE sequence>? ORDER BY sequence", (sequence,)).fetchall()
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            raise StorageError("SQLite transaction failed") from None
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        logger = logging.getLogger("resolveai.operations")
        if logger.handlers and events:
            from resolveai.models.domain import AuditEvent
            from resolveai.services.logging import log_event
            for event in events:
                log_event(logger, AuditEvent.model_validate_json(event["payload"]))

    def initialize(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            raise StorageError("SQLite directory unavailable") from None
        with self.transaction() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2):
                raise StorageError("Unsupported schema version")
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute("PRAGMA user_version=1")
            if version < 2:
                connection.execute("ALTER TABLE incidents ADD COLUMN request_digest TEXT")
                connection.execute("PRAGMA user_version=2")

    def initialize_tools(self):
        """Additive component migration preserves the accepted incident schema version."""
        self.initialize()
        with self.transaction() as connection:
            for statement in TOOL_SCHEMA.split(";"):
                if statement.strip():
                    connection.execute(statement)
            connection.execute("INSERT OR IGNORE INTO tool_schema_version VALUES(1)")
