import logging
import time

import pytest
from pydantic import ValidationError

from resolveai.agents.contracts import TriageOutput
from resolveai.agents.demo import triage_reply
from resolveai.agents.gateway import ExecutionBudget, Failure, LLMGateway, LLMRequest, OllamaTransport, ScriptedTransport, TransportFailure
from resolveai.config.settings import Settings


def request(**changes):
    return LLMRequest(**{"ticket_id": "SYN-ticket", "workflow_id": "SYN-workflow", "correlation_id": "SYN-run",
        "template_id": "triage", "template_version": 1, "instructions": "Trusted instructions",
        "evidence_json": '{"description":"password=synthetic-secret"}', **changes})


def gateway(responses, settings=None, budget=None, logger=None):
    settings = settings or Settings()
    budget = budget or ExecutionBudget("SYN-run", settings)
    transport = ScriptedTransport(responses)
    return LLMGateway(settings, transport, budget, logger), transport, budget


def test_valid_structured_output_and_logging(caplog):
    value, transport, budget = gateway([triage_reply()], logger=logging.getLogger("gateway-test"))
    with caplog.at_level(logging.INFO):
        result = value.generate(request(), TriageOutput)
    assert result.error is None and result.output["category"] == "password_reset"
    assert budget.snapshot()["llm_requests"] == 1 and transport.calls[0][0] == "Trusted instructions"
    assert "synthetic-secret" not in caplog.text and "llm_attempt" in caplog.text
    assert "synthetic-secret" not in transport.calls[0][1]


@pytest.mark.parametrize("invalid", ["not json", "{}", '{"category":"invalid"}',
    {"category": "invalid"}, "x"*16001, '{"category":"unknown","category":"password_reset"}',
    {**triage_reply(), "confidence": "0.95"}])
def test_corrective_retry(invalid):
    value, transport, budget = gateway([invalid, triage_reply()])
    result = value.generate(request(), TriageOutput)
    assert result.error is None and result.attempts == 2
    assert budget.snapshot()["llm_requests"] == 2 and len(transport.calls) == 2


@pytest.mark.parametrize("fault,expected", [
    (TransportFailure(Failure.TIMEOUT, True), Failure.TIMEOUT),
    (TransportFailure(Failure.CONNECTION, True), Failure.CONNECTION),
    (TransportFailure(Failure.MODEL_UNAVAILABLE), Failure.MODEL_UNAVAILABLE),
])
def test_transient_and_nontransient_failures(fault, expected):
    value, transport, _ = gateway([fault, triage_reply()])
    result = value.generate(request(), TriageOutput)
    if fault.transient:
        assert result.error is None and result.attempts == 2
    else:
        assert result.error == expected and result.attempts == 1


def test_shared_retry_allowance_exhaustion():
    value, transport, budget = gateway([TransportFailure(Failure.CONNECTION, True), "bad", triage_reply()])
    result = value.generate(request(), TriageOutput)
    assert result.error == Failure.INVALID_OUTPUT and result.attempts == 2
    assert len(transport.calls) == 2 and budget.snapshot()["llm_requests"] == 2


def test_request_budget_across_gateways():
    settings = Settings(max_llm_requests=2)
    budget = ExecutionBudget("SYN-run", settings)
    first, _, _ = gateway([triage_reply()], settings, budget)
    second, transport, _ = gateway([triage_reply(), triage_reply()], settings, budget)
    assert first.generate(request(), TriageOutput).error is None
    assert second.generate(request(), TriageOutput).error is None
    assert second.generate(request(), TriageOutput).error == Failure.BUDGET_EXHAUSTED
    assert len(transport.calls) == 1


def test_default_six_attempt_and_twenty_node_ceiling():
    value, transport, budget = gateway(["bad", triage_reply()]*3)
    for _ in range(3):
        assert value.generate(request(), TriageOutput).error is None
    assert value.generate(request(), TriageOutput).error == Failure.BUDGET_EXHAUSTED
    assert len(transport.calls) == budget.snapshot()["llm_requests"] == 6
    for _ in range(20):
        budget.reserve_node("SYN-run")
    with pytest.raises(TransportFailure, match="BUDGET_EXHAUSTED"):
        budget.reserve_node("SYN-run")


def test_deadline_and_hard_timeout():
    def slow(*args):
        time.sleep(.05)
        return triage_reply()
    value, transport, _ = gateway([slow, triage_reply()], Settings(llm_timeout=.01))
    assert value.generate(request(), TriageOutput).error == Failure.TIMEOUT
    assert len(transport.calls) == 1
    clock = [0.]
    budget = ExecutionBudget("SYN-run", Settings(workflow_deadline=2), clock=lambda: clock[0])
    value, transport, _ = gateway([triage_reply()], budget=budget)
    clock[0] = 1.5
    assert value.generate(request(), TriageOutput).error is None
    assert transport.calls[0][3] == .5
    clock[0] = 2
    assert value.generate(request(), TriageOutput).error == Failure.BUDGET_EXHAUSTED


@pytest.mark.parametrize("changes", [{"instructions": "x"*8001}, {"evidence_json": "x"*20001}])
def test_oversized_input(changes):
    with pytest.raises(ValidationError):
        request(**changes)


def test_invalid_evidence_does_not_consume_attempt():
    value, transport, budget = gateway([triage_reply()])
    result = value.generate(request(evidence_json="not JSON"), TriageOutput)
    assert result.error == Failure.INVALID_INPUT and not transport.calls
    assert budget.snapshot()["llm_requests"] == 0


def test_ollama_transport_disabled_and_mocked_client(monkeypatch):
    from types import SimpleNamespace
    import langchain_ollama
    settings = Settings(ollama_base_url="https://example.invalid", ollama_model="synthetic-model")
    with pytest.raises(TransportFailure):
        OllamaTransport(settings)
    seen = {}
    class MockChat:
        def __init__(self, **kwargs):
            seen.update(kwargs)
        def stream(self, messages):
            seen["messages"] = messages
            yield SimpleNamespace(content='{"ok":')
            yield SimpleNamespace(content='true}')
    monkeypatch.setattr(langchain_ollama, "ChatOllama", MockChat)
    transport = OllamaTransport(settings, allow_live=True)
    assert transport.invoke("trusted", "untrusted", {}, 1) == '{"ok":true}'
    assert seen["messages"] == [("system", "trusted"), ("user", "untrusted")]
    assert seen["model"] == "synthetic-model" and seen["num_predict"] == 2048
    assert seen["client_kwargs"]["timeout"] == 1 and not seen["client_kwargs"]["follow_redirects"]


def test_run_identity_binding():
    value, transport, _ = gateway([triage_reply(), triage_reply()])
    assert value.generate(request(), TriageOutput).error is None
    for changes in ({"ticket_id": "other"}, {"workflow_id": "other"}, {"correlation_id": "other"}):
        result = value.generate(request(**changes), TriageOutput)
        assert result.error == Failure.INVALID_INPUT and result.attempts == 0
    assert len(transport.calls) == 1


def test_hard_timeout_stops_subsequent_requests():
    def slow(*args):
        time.sleep(.1)
        return triage_reply()
    value, transport, _ = gateway([slow, triage_reply()], Settings(llm_timeout=.01))
    assert value.generate(request(), TriageOutput).error == Failure.TIMEOUT
    result = value.generate(request(), TriageOutput)
    assert result.error == Failure.BUDGET_EXHAUSTED and result.attempts == 0
    assert len(transport.calls) == 1
