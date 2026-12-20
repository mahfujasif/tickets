import sqlite3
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


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)

    @contextmanager
    def transaction(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("BEGIN IMMEDIATE")
            yield connection
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            raise StorageError("SQLite transaction failed") from None
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise StorageError("Unsupported schema version")
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        connection.execute(statement)
                connection.execute("PRAGMA user_version=1")
