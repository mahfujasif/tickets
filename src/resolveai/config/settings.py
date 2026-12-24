import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import Field, SecretStr, field_validator, model_validator

from resolveai.models.domain import Backend, Model


class Settings(Model):
    incident_backend: Backend = Backend.SQLITE
    ollama_base_url: str = ""
    ollama_model: str = "llama3.2"
    ollama_generate_endpoint: str = "/api/generate"
    llm_temperature: float = Field(default=0.0, ge=0, le=1)
    llm_timeout: float = Field(default=45, gt=0, le=120)
    llm_max_retries: int = Field(default=1, ge=0, le=1)
    workflow_deadline: float = Field(default=120, gt=0, le=120)
    max_graph_nodes: int = Field(default=20, ge=1, le=20)
    max_tool_calls: int = Field(default=12, ge=1, le=12)
    max_llm_requests: int = Field(default=6, ge=1, le=6)
    max_remediation_rounds: int = Field(default=2, ge=1, le=2)
    simulation_mode: bool = True
    database_path: Path = Path("data/resolveai.sqlite3")
    dataset_path: Path = Path("data")
    log_path: Path = Path("logs/resolveai.log")
    generation_seed: int = 42
    retrieval_top_k: int = Field(default=3, ge=1, le=10)
    retrieval_min_score: float = Field(default=0.40, gt=0, le=1)
    retrieval_category_fallback: bool = True
    retrieval_cross_category: bool = True
    servicenow_instance_url: str = ""
    servicenow_username: SecretStr = SecretStr("")
    servicenow_password: SecretStr = SecretStr("")
    servicenow_token: SecretStr = SecretStr("")
    servicenow_request_timeout: float = Field(default=15, gt=0, le=60)
    servicenow_max_retries: int = Field(default=1, ge=0, le=3)
    servicenow_scope_ids: str = ""
    servicenow_scope_file: Path | None = None
    servicenow_windows_trust: bool = False

    @field_validator("simulation_mode")
    @classmethod
    def simulation_required(cls, value):
        if not value:
            raise ValueError("Infrastructure simulation is mandatory")
        return value

    @field_validator("database_path", "dataset_path", "log_path", "servicenow_scope_file")
    @classmethod
    def workspace_paths(cls, value):
        if value is not None and not value.resolve().is_relative_to(Path.cwd().resolve()):
            raise ValueError("Configuration paths must remain inside the workspace")
        return value

    @model_validator(mode="after")
    def validate_backend(self):
        if self.ollama_base_url:
            ollama = urlsplit(self.ollama_base_url)
            if ollama.scheme not in ("http", "https") or not ollama.hostname or ollama.username or ollama.password:
                raise ValueError("Invalid Ollama origin")
        if self.incident_backend == Backend.SERVICENOW:
            url = urlsplit(self.servicenow_instance_url)
            if (url.scheme != "https" or not url.hostname or url.username or url.password
                    or url.path not in ("", "/") or url.query or url.fragment):
                raise ValueError("ServiceNow requires an authorised HTTPS origin")
            username = bool(self.servicenow_username.get_secret_value())
            password = bool(self.servicenow_password.get_secret_value())
            token = bool(self.servicenow_token.get_secret_value())
            if username != password or (username and token) or not (username or token):
                raise ValueError("Configure one approved authentication method")
            if not self.servicenow_scope_ids and not self.servicenow_scope_file:
                raise ValueError("Explicit ServiceNow scope is required")
            if self.servicenow_scope_ids and any(
                not re.fullmatch(r"[a-f0-9]{32}", item.strip()) for item in self.servicenow_scope_ids.split(",")
            ):
                raise ValueError("Invalid approved ServiceNow record identifier")
        return self


def load_settings(env_file: Path = Path(".env")) -> Settings:
    values = {**dotenv_values(env_file), **os.environ}
    return Settings.model_validate({
        name: values[name.upper()] for name in Settings.model_fields
        if values.get(name.upper()) not in (None, "")
    })
