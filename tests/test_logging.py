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
