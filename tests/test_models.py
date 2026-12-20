import pytest
from pydantic import ValidationError

from resolveai.config.settings import Settings
from resolveai.models.domain import Incident, IncidentFilter, IncidentPatch


def test_configuration_defaults():
    settings = Settings()
    assert settings.incident_backend == "sqlite"
    assert settings.llm_timeout == 45
    assert settings.workflow_deadline == 120
    assert settings.max_graph_nodes == 20
    assert settings.max_tool_calls == 12
    assert settings.max_llm_requests == 6
    assert settings.max_remediation_rounds == 2


@pytest.mark.parametrize("values", [
    {"simulation_mode": False}, {"incident_backend": "other"},
    {"max_tool_calls": 13}, {"incident_backend": "servicenow"},
    {"incident_backend": "servicenow", "servicenow_instance_url": "http://example.invalid"},
])
def test_invalid_configuration(values):
    with pytest.raises(ValidationError):
        Settings(**values)


def test_unclassified_incident():
    incident = Incident(number="INC001", title="Demo", description="Synthetic issue",
                        caller="SYN-user", target_id="SYN-target")
    assert incident.category is None
    assert incident.status == "NEW"
    assert incident.created_at.utcoffset().total_seconds() == 0


def test_generic_status_update_rejected():
    with pytest.raises(ValidationError):
        IncidentPatch(status="CLOSED")


def test_pagination_limit():
    with pytest.raises(ValidationError):
        IncidentFilter(page_size=51)


def test_workspace_path_restriction():
    with pytest.raises(ValidationError):
        Settings(database_path="../outside.sqlite3")


def test_partial_basic_credentials_with_token_rejected():
    with pytest.raises(ValidationError):
        Settings(incident_backend="servicenow", servicenow_instance_url="https://example.invalid",
                 servicenow_username="synthetic", servicenow_token="synthetic-token",
                 servicenow_scope_ids="a"*32)


@pytest.mark.parametrize("values", [{"pool_active": 11, "pool_capacity": 10},
    {"disk_percent": 20, "capacity_bytes": 100, "eligible_temp_bytes": 21}])
def test_target_capacity_invariants(values):
    from resolveai.models.domain import TargetState
    with pytest.raises(ValidationError):
        TargetState(**values)
