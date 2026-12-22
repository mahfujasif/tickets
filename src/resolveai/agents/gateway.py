import json
import logging
import re
from enum import StrEnum
from queue import Empty, Queue
from threading import Lock, Thread
from time import perf_counter
from typing import Protocol

from pydantic import BaseModel, Field, ValidationError

from resolveai.agents.diagnostic_output import SyntheticDiagnostics
from resolveai.config.settings import Settings
from resolveai.models.domain import Identifier, Model, utc_now
from resolveai.security.redaction import redact


class Failure(StrEnum):
    INVALID_INPUT = "INVALID_INPUT"
    INVALID_OUTPUT = "INVALID_OUTPUT"
    TIMEOUT = "TIMEOUT"
    CONNECTION = "CONNECTION"
    MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    SECURITY_CONCERN = "SECURITY_CONCERN"
    INSUFFICIENT_INFORMATION = "INSUFFICIENT_INFORMATION"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    UNSUPPORTED = "UNSUPPORTED"
    NO_KNOWLEDGE = "NO_KNOWLEDGE"
    DIAGNOSTIC_FAILURE = "DIAGNOSTIC_FAILURE"
    CONTRADICTORY_EVIDENCE = "CONTRADICTORY_EVIDENCE"
    NO_ELIGIBLE_ACTION = "NO_ELIGIBLE_ACTION"
    VERIFICATION_FAILURE = "VERIFICATION_FAILURE"


class TransportFailure(RuntimeError):
    def __init__(self, code: Failure, transient=False, *, detail=None, http_status=None):
        super().__init__(code)
        self.code, self.transient = code, transient
        self.detail = detail
        self.http_status = http_status


class SemanticFailure(TransportFailure):
    """A deterministic validation failure with application-authored feedback."""
    def __init__(self, rule, feedback, *, retryable=False, details=None, code=Failure.INVALID_OUTPUT):
        super().__init__(code, retryable, detail="semantic_validation")
        self.rule, self.feedback = rule, feedback
        self.details = details or []


class ExecutionBudget:
    """One trusted application-owned object per run; counters are never model inputs."""
    def __init__(self, correlation_id, settings: Settings | None = None, clock=perf_counter):
        settings = Settings.model_validate((settings or Settings()).model_dump())
        self.correlation_id = correlation_id
        self._clock = clock
        self._started = clock()
        self._deadline = settings.workflow_deadline
        self._max_requests = settings.max_llm_requests
        self._max_nodes = settings.max_graph_nodes
        self._requests = self._nodes = 0
        self._lock = Lock()
        self._binding = None
        self._hard_timeout = False
        self._knowledge_fingerprints = set()

    @property
    def remaining(self):
        return max(0., self._deadline-(self._clock()-self._started))

    def bind(self, ticket_id, workflow_id, correlation_id):
        with self._lock:
            binding = (ticket_id, workflow_id, correlation_id)
            if correlation_id != self.correlation_id or (self._binding is not None and self._binding != binding):
                raise TransportFailure(Failure.INVALID_INPUT)
            self._binding = binding

    def record_knowledge(self, fingerprint):
        with self._lock:
            self._knowledge_fingerprints.add(fingerprint)

    def has_knowledge(self, fingerprint):
        with self._lock:
            return fingerprint in self._knowledge_fingerprints

    def stop_after_timeout(self):
        with self._lock:
            self._hard_timeout = True

    def reserve_request(self):
        with self._lock:
            if self._hard_timeout or self.remaining <= 0 or self._requests >= self._max_requests:
                raise TransportFailure(Failure.BUDGET_EXHAUSTED)
            self._requests += 1

    def reserve_node(self, correlation_id):
        with self._lock:
            if correlation_id != self.correlation_id or self.remaining <= 0 or self._nodes >= self._max_nodes:
                raise TransportFailure(Failure.BUDGET_EXHAUSTED)
            self._nodes += 1

    def snapshot(self):
        return {"llm_requests": self._requests, "node_visits": self._nodes,
                "remaining_seconds": round(self.remaining, 3)}


class LLMRequest(Model):
    ticket_id: Identifier
    correlation_id: Identifier
    workflow_id: Identifier
    template_id: Identifier
    template_version: int = Field(ge=1)
    instructions: str = Field(min_length=1, max_length=8000)
    evidence_json: str = Field(max_length=20000)


class LLMResponse(Model):
    model: str
    output: dict | None = None
    error: Failure | None = None
    attempts: int = Field(ge=0, le=2)
    duration_ms: int = Field(ge=0)


class Transport(Protocol):
    def invoke(self, instructions: str, evidence: str, schema: dict, timeout: float) -> str: ...


class ScriptedTransport:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def invoke(self, instructions, evidence, schema, timeout):
        self.calls.append((instructions, evidence, schema, timeout))
        try:
            response = next(self.responses)
        except StopIteration:
            raise TransportFailure(Failure.MODEL_UNAVAILABLE) from None
        if isinstance(response, Exception):
            raise response
        if callable(response):
            response = response(instructions, evidence, schema, timeout)
        return json.dumps(response) if isinstance(response, dict) else response


class OllamaTransport:
    def __init__(self, settings: Settings, *, allow_live=False):
        if not allow_live:
            raise TransportFailure(Failure.MODEL_UNAVAILABLE)
        if not settings.ollama_base_url:
            raise TransportFailure(Failure.MODEL_UNAVAILABLE)
        self.settings = settings

    def invoke(self, instructions, evidence, schema, timeout):
        from langchain_ollama import ChatOllama
        import httpx
        import ollama
        try:
            model = ChatOllama(model=self.settings.ollama_model, base_url=self.settings.ollama_base_url,
                temperature=self.settings.llm_temperature, format=schema, num_predict=2048,
                client_kwargs={"timeout": timeout, "follow_redirects": False, "trust_env": False})
            chunks, size, started = [], 0, perf_counter()
            for item in model.stream([("system", instructions), ("user", evidence)]):
                if perf_counter()-started >= timeout:
                    raise TransportFailure(Failure.TIMEOUT)
                if not isinstance(item.content, str):
                    raise TransportFailure(Failure.INVALID_OUTPUT, True, detail="non_text_stream_chunk")
                size += len(item.content.encode("utf-8"))
                if size > 16000:
                    raise TransportFailure(Failure.INVALID_OUTPUT, True, detail="stream_size_limit")
                chunks.append(item.content)
            return "".join(chunks)
        except httpx.TimeoutException:
            raise TransportFailure(Failure.TIMEOUT, True) from None
        except httpx.TransportError:
            raise TransportFailure(Failure.CONNECTION, True) from None
        except ollama.ResponseError as exc:
            status = getattr(exc, "status_code", 0)
            raise TransportFailure(Failure.MODEL_UNAVAILABLE, status >= 500,
                detail="http_request_rejected" if 400 <= status < 500 else "http_response_error", http_status=status) from None
        except ConnectionError:
            raise TransportFailure(Failure.CONNECTION, True) from None


def _bounded_invoke(transport, instructions, evidence, schema, timeout, budget):
    result = Queue(maxsize=1)
    def call():
        try:
            result.put((True, transport.invoke(instructions, evidence, schema, timeout)))
        except Exception as exc:
            result.put((False, exc))
    Thread(target=call, daemon=True).start()
    try:
        ok, value = result.get(timeout=timeout)
    except Empty:
        # Stop further requests in this run while transport cancellation is uncertain.
        budget.stop_after_timeout()
        raise TransportFailure(Failure.TIMEOUT) from None
    if not ok:
        raise value
    return value


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON field")
        result[key] = value
    return result


def sanitize(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, dict):
        return {key: "[REDACTED]" if re.fullmatch(r"(?i)(password|passwd|token|secret|authorization|api[_-]?key|client[_-]?secret|access[_-]?token|refresh[_-]?token)", key)
                else sanitize(item) for key, item in value.items()}
    return value


class LLMGateway:
    def __init__(self, settings: Settings, transport: Transport, budget: ExecutionBudget, logger=None, *, diagnostic=None):
        self.settings = Settings.model_validate(settings.model_dump())
        self.transport, self.budget = transport, budget
        self.logger = logger or logging.getLogger("resolveai.operations")
        self.diagnostic = diagnostic

    def generate(self, request: LLMRequest, schema: type[BaseModel], *, semantic=None, wire_schema=None, security_check=None, preflight=None, bind_metadata=None) -> LLMResponse:
        request = LLMRequest.model_validate(request.model_dump())
        started = perf_counter()
        diagnostic = self.diagnostic if all(value.startswith("SYN-") for value in
            (request.ticket_id, request.workflow_id, request.correlation_id)) else None
        attempts = 0
        error = Failure.INVALID_INPUT
        output = None
        feedback = ""
        try:
            payload = json.loads(request.evidence_json, object_pairs_hook=unique_object)
            if not isinstance(payload, dict):
                raise ValueError("Evidence must be a JSON object")
            evidence = json.dumps(sanitize(payload), ensure_ascii=False)
            if len(evidence) > 20000:
                raise ValueError("Evidence exceeds limit")
        except (ValueError, TypeError):
            return LLMResponse(model=self.settings.ollama_model, error=error, attempts=0,
                               duration_ms=int((perf_counter()-started)*1000))
        try:
            self.budget.bind(request.ticket_id, request.workflow_id, request.correlation_id)
        except TransportFailure as exc:
            return LLMResponse(model=self.settings.ollama_model, error=exc.code, attempts=0,
                               duration_ms=int((perf_counter()-started)*1000))
        if request.correlation_id == self.budget.correlation_id:
            for attempt in range(self.settings.llm_max_retries+1):
                reserved = False
                retryable = False
                detail = "transport"
                validation_metadata = None
                attempt_start = perf_counter()
                try:
                    self.budget.reserve_request()
                    reserved = True
                    attempts += 1
                    timeout = min(45., self.settings.llm_timeout, self.budget.remaining)
                    if timeout <= 0:
                        raise TransportFailure(Failure.BUDGET_EXHAUSTED)
                    instructions = request.instructions
                    if attempt:
                        instructions += "\nReturn only a valid JSON object matching the schema. Previous attempt failed validation or transport."
                        if feedback:
                            instructions += "\nValidation feedback: " + feedback
                    raw = _bounded_invoke(self.transport, instructions, evidence,
                                          wire_schema if wire_schema is not None else schema.model_json_schema(), timeout, self.budget)
                    if diagnostic:
                        diagnostic.response(raw, schema)
                    if not isinstance(raw, str) or len(raw.encode("utf-8")) > 16000:
                        raise TransportFailure(Failure.INVALID_OUTPUT, True, detail="response_type_or_size")
                    if self.budget.remaining <= 0:
                        raise TransportFailure(Failure.BUDGET_EXHAUSTED)
                    detail = "empty_response" if not raw.strip() else "json_parse"
                    if security_check and security_check(raw):
                        raise TransportFailure(Failure.SECURITY_CONCERN)
                    parsed = json.loads(raw, object_pairs_hook=unique_object)
                    if security_check and security_check(json.dumps(parsed, ensure_ascii=False)):
                        raise TransportFailure(Failure.SECURITY_CONCERN)
                    if preflight:
                        detail = "response_preflight"
                        preflight(parsed)
                    if bind_metadata:
                        detail = "metadata_binding"
                        original_ids = parsed.get("evidence_ids") if isinstance(parsed, dict) else None
                        original_count = len(original_ids) if isinstance(original_ids, list) else None
                        parsed = bind_metadata(parsed)
                        canonical_ids = parsed.get("evidence_ids") if isinstance(parsed, dict) else None
                        if (original_count is not None and isinstance(canonical_ids, list) and len(canonical_ids) < original_count):
                            if diagnostic:
                                diagnostic.event("reference_canonicalisation", field="evidence_ids", supplied_count=original_count,
                                    unique_count=len(canonical_ids), removed_count=original_count-len(canonical_ids))
                            self.logger.info(json.dumps({"event_type": "reference_canonicalisation", "timestamp": utc_now().isoformat(),
                                "ticket_id": request.ticket_id, "workflow_id": request.workflow_id, "correlation_id": request.correlation_id, "field": "evidence_ids",
                                "supplied_count": original_count, "unique_count": len(canonical_ids)}))
                    detail = "schema_validation"
                    validated = schema.model_validate(parsed).model_dump(mode="json")
                    detail = "sanitized_schema_validation"
                    output = schema.model_validate(sanitize(validated)).model_dump(mode="json")
                    if semantic:
                        semantic(schema.model_validate(output))
                    detail = "validated"
                    error = None
                except (ValidationError, ValueError) as exc:
                    output = None
                    error, retryable = Failure.INVALID_OUTPUT, True
                    validation_metadata = SyntheticDiagnostics.validation_metadata(detail, exc, schema)
                    feedback = "Correct these schema or JSON errors: " + json.dumps(validation_metadata, ensure_ascii=True)[:1600]
                    if diagnostic:
                        diagnostic.validation(detail, exc, schema)
                except SemanticFailure as exc:
                    output = None
                    error, retryable = exc.code, exc.transient
                    detail, feedback = exc.detail, exc.feedback
                    validation_metadata = {"stage": detail, "rule": exc.rule, "details": exc.details[:8]}
                    if diagnostic:
                        diagnostic.semantic(request.template_id, [exc.rule], retryable=retryable, details=exc.details)
                except TransportFailure as exc:
                    output = None
                    error, retryable = exc.code, exc.transient
                    detail = exc.detail or "transport_or_budget"
                    safe_transport_details = {"non_text_stream_chunk", "stream_size_limit", "response_type_or_size",
                                              "http_request_rejected", "http_response_error"}
                    validation_metadata = {"stage": "transport_or_budget",
                        "reason": detail if detail in safe_transport_details else exc.code.value}
                    if type(exc.http_status) is int and 100 <= exc.http_status <= 599:
                        validation_metadata["http_status"] = exc.http_status
                    if diagnostic and exc.http_status is not None:
                        diagnostic.event("http_failure", status=exc.http_status, stage=detail)
                except TimeoutError:
                    error, retryable = Failure.TIMEOUT, True
                    validation_metadata = {"stage": "transport", "reason": "TIMEOUT"}
                except ConnectionError:
                    error, retryable = Failure.CONNECTION, True
                    validation_metadata = {"stage": "transport", "reason": "CONNECTION"}
                except Exception:
                    output = None
                    error = Failure.MODEL_UNAVAILABLE
                    validation_metadata = {"stage": "transport_or_validation", "reason": "MODEL_UNAVAILABLE"}
                self._log(request, attempts if reserved else None, error, attempt_start, validation_metadata)
                if diagnostic:
                    if error is None:
                        reason = "success"
                    elif not retryable:
                        reason = "non_retryable"
                    elif attempt >= self.settings.llm_max_retries:
                        reason = "configured_retry_limit"
                    elif self.budget.remaining <= 0 or self.budget.snapshot()["llm_requests"] >= self.settings.max_llm_requests:
                        reason = "budget_exhausted"
                    else:
                        reason = "corrective_or_transient_retry"
                    diagnostic.attempt(request.template_id, attempts, detail, error, retryable, reason)
                if error is None or not retryable:
                    break
        return LLMResponse(model=self.settings.ollama_model, output=output, error=error, attempts=attempts,
                           duration_ms=int((perf_counter()-started)*1000))

    def _log(self, request, attempts, error, started, validation_metadata=None):
        self.logger.info(json.dumps({"timestamp": utc_now().isoformat(), "event_type": "llm_attempt" if attempts is not None else "llm_budget_rejection",
            "ticket_id": request.ticket_id, "workflow_id": request.workflow_id, "correlation_id": request.correlation_id,
            "template": request.template_id, "version": request.template_version, "model": self.settings.ollama_model,
            "attempt": attempts, "validation": "passed" if error is None else "failed",
            "retry_reason": error, "decision_summary": json.dumps(validation_metadata, ensure_ascii=True)[:3000] if validation_metadata else "llm_attempt" if attempts is not None else "llm_budget_rejection", "budget": self.budget.snapshot(), "duration_ms": int((perf_counter()-started)*1000)}))
