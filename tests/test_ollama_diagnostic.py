import json

import pytest

from resolveai.agents import ollama_diagnostic, live_smoke
from resolveai.agents.contracts import TriageOutput
from resolveai.agents.demo import scripted_replies, triage_reply
from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.agents.gateway import ExecutionBudget, Failure, LLMGateway, ScriptedTransport, TransportFailure
from resolveai.config.settings import Settings
from test_llm_gateway import request


def events():
    records = []
    return SyntheticDiagnostics(lambda value: records.append(json.loads(value))), records


@pytest.mark.parametrize("raw,stage,expected_type", [
    ("", "empty_response", None), ("```json\n{}\n```", "json_parse", None),
    ("{}", "schema_validation", "missing"),
    (json.dumps(triage_reply(confidence="0.9")), "schema_validation", "float_type"),
    (json.dumps(triage_reply(category="invalid_enum")), "schema_validation", "enum"),
])
def test_diagnostic_gateway_failure_stages(raw, stage, expected_type):
    diagnostic, records = events()
    settings = Settings(llm_max_retries=0)
    transport = ScriptedTransport([raw])
    result = LLMGateway(settings, transport, ExecutionBudget("SYN-run", settings), diagnostic=diagnostic).generate(request(), TriageOutput)
    assert result.error == Failure.INVALID_OUTPUT and result.attempts == 1
    assert records[-1]["stage"] == stage and records[-1]["retry_decision"] == "configured_retry_limit"
    if expected_type:
        assert expected_type in [item["type"] for item in records[1]["errors"]]


def test_diagnostic_preview_masks_unknown_content_and_bounds_size():
    diagnostic, records = events()
    diagnostic.response('password=secret-unique https://private.invalid/ 123.45.67.89 ' + 'x'*3000, TriageOutput)
    value = json.dumps(records)
    assert all(word not in value for word in ("secret-unique", "private.invalid", "123.45.67.89", "xxx"))
    assert len(records[0]["preview"]) <= 2048 and records[0]["truncated"]


def test_diagnostic_retry_and_budget_rejection():
    diagnostic, records = events()
    settings = Settings(max_llm_requests=1)
    transport = ScriptedTransport(["invalid", triage_reply()])
    result = LLMGateway(settings, transport, ExecutionBudget("SYN-run", settings), diagnostic=diagnostic).generate(request(), TriageOutput)
    assert result.error == Failure.BUDGET_EXHAUSTED and result.attempts == 1
    assert any(item.get("retry_decision") == "budget_exhausted" for item in records)
    assert len(transport.calls) == 1


def test_diagnostic_retry_success_and_default_no_preview(caplog):
    diagnostic, records = events()
    settings = Settings()
    transport = ScriptedTransport(["invalid", triage_reply()])
    result = LLMGateway(settings, transport, ExecutionBudget("SYN-run", settings), diagnostic=diagnostic).generate(request(), TriageOutput)
    assert result.error is None and result.attempts == 2
    assert any(item.get("retry_decision") == "corrective_or_transient_retry" for item in records)
    value = LLMGateway(settings, ScriptedTransport(["unique-private-response"]), ExecutionBudget("SYN-run", settings))
    value.generate(request(), TriageOutput)
    assert "unique-private-response" not in caplog.text


def test_semantic_failure_is_one_attempt(monkeypatch):
    diagnostic, records = events()
    replies = scripted_replies()
    replies[0] = triage_reply(category="vpn_connectivity")
    transport = ScriptedTransport(replies)
    assert live_smoke.run_checks(Settings(), lambda *a, **kw: transport, diagnostic=diagnostic) == 1
    assert any(item.get("failed_rules") == ["expected_category"] for item in records)
    assert len(transport.calls) == 4


@pytest.mark.parametrize("first_failure", [None, "C_json_mode", "triage"])
def test_progressive_probe_order_and_first_failure(first_failure):
    diagnostic, records = events()
    seen = []
    def probe_factory(settings, mode):
        seen.append(mode)
        response = "ready" if mode in ("generate", "chat") else '{"ok":true}'
        if first_failure == "C_json_mode" and mode == "json":
            response = "bad"
        return ScriptedTransport([response])
    production = scripted_replies()
    if first_failure == "triage":
        production[0] = triage_reply(category="vpn_connectivity")
    transports = iter([ScriptedTransport([{"ok": True}]), ScriptedTransport(production)])
    status = ollama_diagnostic.run_diagnostics(Settings(), diagnostic, probe_factory, lambda *a, **kw: next(transports))
    assert seen == ["generate", "chat", "json", "schema"]
    assert status == int(first_failure is not None)
    assert records[-1]["first_failed_stage"] == first_failure


def test_progressive_probe_disabled(monkeypatch):
    monkeypatch.delenv("RESOLVEAI_LIVE_OLLAMA", raising=False)
    monkeypatch.setattr(ollama_diagnostic, "load_settings", lambda: pytest.fail("must not load"))
    assert ollama_diagnostic.main(["--confirm-synthetic-live", "--diagnostic"]) == 2


def test_actual_probe_transport_modes_are_distinct(monkeypatch):
    from types import SimpleNamespace
    captured = []
    class Chat:
        def __init__(self, **kwargs):
            captured.append(kwargs)
        def invoke(self, messages):
            assert messages[0][0] in ("user", "system")
            return SimpleNamespace(content='{"ok":true}')
    class Session:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def post(self, url, **kwargs):
            assert url == "https://example.invalid/api/generate"
            assert kwargs["json"]["stream"] is False and kwargs["allow_redirects"] is False
            return SimpleNamespace(status_code=200, json=lambda: {"done": True, "response": "ready"})
    monkeypatch.setattr(ollama_diagnostic, "ChatOllama", Chat)
    monkeypatch.setattr(ollama_diagnostic.requests, "Session", Session)
    settings = Settings(ollama_base_url="https://example.invalid")
    for mode in ("generate", "chat", "json", "schema"):
        assert ollama_diagnostic.ProbeTransport(settings, mode).invoke("synthetic", "", ollama_diagnostic.NATIVE_SCHEMA, 1)
    assert "format" not in captured[0]
    assert captured[1]["format"] == "json"
    assert captured[2]["format"] == ollama_diagnostic.NATIVE_SCHEMA
    assert all(item["model"] == settings.ollama_model for item in captured)


def test_http_rejection_status_without_raw_body(monkeypatch):
    import ollama
    import langchain_ollama
    from resolveai.agents.gateway import OllamaTransport
    class Chat:
        def __init__(self, **kwargs):
            pass
        def stream(self, messages):
            raise ollama.ResponseError("secret failure at https://private.invalid", 400)
    monkeypatch.setattr(langchain_ollama, "ChatOllama", Chat)
    diagnostic, records = events()
    settings = Settings(ollama_base_url="https://example.invalid")
    gateway = LLMGateway(settings, OllamaTransport(settings, allow_live=True), ExecutionBudget("SYN-run", settings), diagnostic=diagnostic)
    result = gateway.generate(request(), TriageOutput)
    assert result.error == Failure.MODEL_UNAVAILABLE and result.attempts == 1
    assert any(item.get("status") == 400 for item in records)
    assert "private.invalid" not in json.dumps(records)
