"""Progressive, opt-in synthetic Ollama compatibility checks. No incident access."""
import argparse
import json
import os
from time import perf_counter

import httpx
import ollama
import requests
from langchain_ollama import ChatOllama
from pydantic import BaseModel, ConfigDict, StrictBool, ValidationError

from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.agents.gateway import (ExecutionBudget, Failure, LLMGateway, LLMRequest,
    OllamaTransport, TransportFailure, _bounded_invoke, unique_object)
from resolveai.agents.live_smoke import run_checks
from resolveai.config.settings import load_settings


class MinimalResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ok: StrictBool


TEXT = "Reply with the word ready for this synthetic test."
NATIVE_SCHEMA = MinimalResponse.model_json_schema()
JSON_PROMPT = 'Return only a JSON object with the boolean field ok set to true.'


class ProbeTransport:
    def __init__(self, settings, mode):
        self.settings, self.mode = settings, mode

    def invoke(self, instructions, evidence, schema, timeout):
        settings = self.settings
        try:
            if self.mode == "generate":
                with requests.Session() as session:
                    session.trust_env = False
                    response = session.post(settings.ollama_base_url.rstrip("/") + settings.ollama_generate_endpoint,
                        json={"model": settings.ollama_model, "prompt": instructions, "stream": False},
                        timeout=(min(5, timeout), timeout), allow_redirects=False)
                    if response.status_code != 200:
                        raise TransportFailure(Failure.MODEL_UNAVAILABLE, detail="http_request_rejected", http_status=response.status_code)
                    payload = response.json()
                    if not isinstance(payload, dict) or payload.get("done") is not True or payload.get("error"):
                        raise TransportFailure(Failure.INVALID_OUTPUT, detail="generation_envelope")
                    return payload.get("response")
            options = {"model": settings.ollama_model, "base_url": settings.ollama_base_url,
                "temperature": settings.llm_temperature, "num_predict": 2048,
                "client_kwargs": {"timeout": timeout, "follow_redirects": False, "trust_env": False}}
            if self.mode == "json":
                options["format"] = "json"
            elif self.mode == "schema":
                options["format"] = schema
            messages = [("system", instructions), ("user", evidence)] if self.mode == "schema" else [("user", instructions)]
            return ChatOllama(**options).invoke(messages).content
        except (requests.Timeout, httpx.TimeoutException):
            raise TransportFailure(Failure.TIMEOUT) from None
        except (requests.RequestException, httpx.TransportError):
            raise TransportFailure(Failure.CONNECTION) from None
        except ollama.ResponseError as exc:
            status = getattr(exc, "status_code", 0)
            raise TransportFailure(Failure.MODEL_UNAVAILABLE, detail="http_request_rejected" if 400 <= status < 500 else "http_response_error", http_status=status) from None


def elementary_check(name, mode, settings, budget, diagnostic, factory):
    started = perf_counter()
    attempts = 0
    error, detail = None, "validated"
    try:
        budget.reserve_request()
        attempts = 1
        raw = _bounded_invoke(factory(settings, mode), TEXT if mode in ("generate", "chat") else JSON_PROMPT,
            '{"synthetic": true}', NATIVE_SCHEMA, min(45., settings.llm_timeout, budget.remaining), budget)
        diagnostic.response(raw, MinimalResponse if mode in ("json", "schema") else None)
        if not isinstance(raw, str) or not raw.strip() or len(raw.encode("utf-8")) > 16000:
            raise TransportFailure(Failure.INVALID_OUTPUT, detail="empty_or_invalid_response")
        if mode in ("json", "schema"):
            detail = "json_parse"
            parsed = json.loads(raw, object_pairs_hook=unique_object)
            detail = "schema_validation"
            if not isinstance(parsed, dict) or set(parsed) != {"ok"} or parsed["ok"] is not True:
                raise TransportFailure(Failure.INVALID_OUTPUT, detail="expected_true")
        detail = "validated"
    except TransportFailure as exc:
        error, detail = exc.code, exc.detail or "transport_or_budget"
        if exc.http_status is not None:
            diagnostic.event("http_failure", status=exc.http_status, stage=detail)
    except (ValueError, ValidationError) as exc:
        error = Failure.INVALID_OUTPUT
        diagnostic.validation(detail, exc, MinimalResponse)
    except Exception:
        error, detail = Failure.MODEL_UNAVAILABLE, "unexpected_transport_error"
    diagnostic.attempt(name, attempts, detail, error, False, "single_attempt_isolation" if error else "success")
    diagnostic.event("stage_result", stage=name, passed=error is None, attempts=attempts,
        duration_ms=int((perf_counter()-started)*1000), error=error)
    return error


def run_diagnostics(settings, diagnostic, probe_factory=ProbeTransport, production_factory=OllamaTransport):
    # A-E form one isolated compatibility run; F/G form a separate synthetic agent run.
    # Neither run exceeds the existing per-run ceiling. No retry on elementary probes.
    budget = ExecutionBudget("SYN-compatibility", settings)
    first_failure = None
    for name, mode in (("A_generate", "generate"), ("B_chat", "chat"), ("C_json_mode", "json"), ("D_native_schema", "schema")):
        error = elementary_check(name, mode, settings, budget, diagnostic, probe_factory)
        if error and first_failure is None:
            first_failure = name
        if error in (Failure.TIMEOUT, Failure.BUDGET_EXHAUSTED):
            diagnostic.event("summary", first_failed_stage=first_failure, remaining_stages="not_run_after_timeout_or_budget")
            return 1
    gateway = LLMGateway(settings, production_factory(settings, allow_live=True), budget, diagnostic=diagnostic)
    result = gateway.generate(LLMRequest(ticket_id="SYN-compatibility", workflow_id="SYN-compatibility",
        correlation_id="SYN-compatibility", template_id="E_minimal_pydantic", template_version=1,
        instructions=JSON_PROMPT, evidence_json='{"synthetic":true}'), MinimalResponse)
    passed = result.error is None and result.output == {"ok": True}
    diagnostic.event("stage_result", stage="E_minimal_pydantic", passed=passed, attempts=result.attempts,
        duration_ms=result.duration_ms, error=result.error or (None if passed else Failure.INVALID_OUTPUT))
    if not passed and first_failure is None:
        first_failure = "E_minimal_pydantic"
    if result.error in (Failure.TIMEOUT, Failure.BUDGET_EXHAUSTED):
        diagnostic.event("summary", first_failed_stage=first_failure, remaining_stages="not_run_after_timeout_or_budget")
        return 1
    diagnostic.event("stage_group", stage="F_triage_and_G_remaining_production_schemas")
    status = run_checks(settings, production_factory, diagnostic=diagnostic)
    if status and first_failure is None:
        first_failure = diagnostic.first_production_failure or "F_or_G"
    diagnostic.event("summary", first_failed_stage=first_failure, passed=first_failure is None)
    return int(first_failure is not None)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm-synthetic-live", action="store_true")
    parser.add_argument("--diagnostic", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_synthetic_live or not args.diagnostic or os.environ.get("RESOLVEAI_LIVE_OLLAMA") != "1":
        print("Disabled. Separate approval, both live opt-ins and --diagnostic are required.")
        return 2
    try:
        return run_diagnostics(load_settings(), SyntheticDiagnostics())
    except (TransportFailure, ValueError):
        print("Diagnostic configuration or transport unavailable")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
