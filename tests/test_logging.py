import json

from resolveai.models.domain import AuditEvent
from resolveai.services.logging import configure_logging, log_event


def test_redacted_log(tmp_path):
    path = tmp_path / "operations.log"
    logger = configure_logging(path)
    event = AuditEvent(correlation_id="run", ticket_id="ticket", component="test",
                       event_type="failure", status="failed", decision_summary="password=SYNsecret",
                       error="token=SYNtoken")
    log_event(logger, event)
    for handler in logger.handlers:
        handler.flush()
        handler.close()
    data = json.loads(path.read_text())
    assert "SYNsecret" not in data["summary"]
    assert "SYNtoken" not in data["error"]
    assert data["correlation_id"] == "run"


def test_quoted_secret_redaction():
    from resolveai.security.redaction import redact
    assert "two words" not in redact('{"password": "two words"}')
    assert "synthetic-token" not in redact("Authorization: Bearer synthetic-token")


def test_commit_only_operational_audit(tmp_path):
    import pytest
    from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
    from resolveai.models.domain import IncidentInput
    from resolveai.storage.database import Database, StorageError

    logger = configure_logging(tmp_path / "commits.log")
    try:
        db = Database(tmp_path / "audit.sqlite3")
        adapter = SQLiteIncidentAdapter(db)
        incident = adapter.create_incident(IncidentInput(title="Synthetic issue", description="Test",
            caller="SYN-user", target_id="SYN-target"), "logged")
        with pytest.raises(StorageError):
            with db.transaction() as connection:
                adapter.audit(connection, incident.id, "rolled_back")
                connection.execute("INSERT INTO work_notes VALUES('bad','missing','{}')")
        text = (tmp_path / "commits.log").read_text()
        assert "intake" in text and "rolled_back" not in text
    finally:
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()


def test_pre_intake_failure_log_contains_no_raw_input(tmp_path):
    import pytest
    from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
    from resolveai.models.domain import IncidentInput
    from resolveai.storage.database import Database
    logger = configure_logging(tmp_path / "denials.log")
    try:
        adapter = SQLiteIncidentAdapter(Database(tmp_path / "denials.sqlite3"))
        input = IncidentInput(title="Synthetic incident", description="password=synthetic-secret",
                              caller="SYN-user", target_id="SYN-target")
        with pytest.raises(ValueError):
            adapter.create_incident(input, "invalid/request")
        text = (tmp_path / "denials.log").read_text()
        assert "failed" in text and "unregistered" in text
        assert "synthetic-secret" not in text and "invalid/request" not in text
    finally:
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)
            handler.close()
