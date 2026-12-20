import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from resolveai.models.domain import AuditEvent
from resolveai.security.redaction import redact


def configure_logging(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("resolveai.operations")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in logger.handlers[:]:
        logger.removeHandler(handler)
        handler.close()
    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    return logger


def log_event(logger, event: AuditEvent):
    logger.info(json.dumps({
        "timestamp": event.timestamp.isoformat(),
        "correlation_id": event.correlation_id,
        "ticket_id": event.ticket_id,
        "component": event.component,
        "event_type": event.event_type,
        "status": event.status,
        "duration_ms": event.duration_ms,
        "error": redact(event.error) if event.error else None,
        "summary": redact(event.decision_summary),
    }))
