from resolveai.config.settings import Settings
from resolveai.integrations.servicenow import Scope, ServiceNowRESTAdapter
from resolveai.integrations.sqlite_adapter import SQLiteIncidentAdapter
from resolveai.models.domain import Backend
from resolveai.storage.database import Database, Denied
from resolveai.services.logging import configure_logging


def incident_adapter(settings: Settings, transport=None):
    db = Database(settings.database_path)
    configure_logging(settings.log_path)
    if settings.incident_backend == Backend.SQLITE:
        return SQLiteIncidentAdapter(db)
    if not settings.servicenow_scope_file:
        raise Denied("Approved ServiceNow scope manifest is required")
    scope = Scope.model_validate_json(settings.servicenow_scope_file.read_text(encoding="utf-8"))
    return ServiceNowRESTAdapter(settings, db, scope, transport)
