import json
import logging
import re
from enum import StrEnum
from queue import Empty, Queue
from threading import Lock, Thread
from time import perf_counter
from typing import Protocol

from pydantic import BaseModel, Field, ValidationError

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
    def __init__(self, code: Failure, transient=False):
        super().__init__(code)
        self.code, self.transient = code, transient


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
                    raise TransportFailure(Failure.INVALID_OUTPUT, True)
                size += len(item.content.encode("utf-8"))
                if size > 16000:
                    raise TransportFailure(Failure.INVALID_OUTPUT, True)
                chunks.append(item.content)
            return "".join(chunks)
        except httpx.TimeoutException:
            raise TransportFailure(Failure.TIMEOUT, True) from None
        except httpx.TransportError:
            raise TransportFailure(Failure.CONNECTION, True) from None
        except ollama.ResponseError as exc:
            status = getattr(exc, "status_code", 0)
            raise TransportFailure(Failure.MODEL_UNAVAILABLE, status >= 500) from None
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
    def __init__(self, settings: Settings, transport: Transport, budget: ExecutionBudget, logger=None):
        self.settings = Settings.model_validate(settings.model_dump())
        self.transport, self.budget = transport, budget
        self.logger = logger or logging.getLogger("resolveai.operations")

    def generate(self, request: LLMRequest, schema: type[BaseModel]) -> LLMResponse:
        request = LLMRequest.model_validate(request.model_dump())
        started = perf_counter()
        attempts = 0
        error = Failure.INVALID_INPUT
        output = None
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
                    raw = _bounded_invoke(self.transport, instructions, evidence,
                                          schema.model_json_schema(), timeout, self.budget)
                    if not isinstance(raw, str) or len(raw.encode("utf-8")) > 16000:
                        raise TransportFailure(Failure.INVALID_OUTPUT, True)
                    if self.budget.remaining <= 0:
                        raise TransportFailure(Failure.BUDGET_EXHAUSTED)
                    validated = schema.model_validate(json.loads(raw, object_pairs_hook=unique_object)).model_dump(mode="json")
                    output = schema.model_validate(sanitize(validated)).model_dump(mode="json")
                    error = None
                except (ValidationError, ValueError):
                    error = Failure.INVALID_OUTPUT
                except TransportFailure as exc:
                    error = exc.code
                    if not exc.transient:
                        self._log(request, attempts if reserved else None, error, attempt_start)
                        break
                except TimeoutError:
                    error = Failure.TIMEOUT
                except ConnectionError:
                    error = Failure.CONNECTION
                except Exception:
                    error = Failure.MODEL_UNAVAILABLE
                    self._log(request, attempts if reserved else None, error, attempt_start)
                    break
                self._log(request, attempts if reserved else None, error, attempt_start)
                if error is None:
                    break
        return LLMResponse(model=self.settings.ollama_model, output=output, error=error, attempts=attempts,
                           duration_ms=int((perf_counter()-started)*1000))

    def _log(self, request, attempts, error, started):
        self.logger.info(json.dumps({"timestamp": utc_now().isoformat(), "event_type": "llm_attempt" if attempts is not None else "llm_budget_rejection",
            "ticket_id": request.ticket_id, "workflow_id": request.workflow_id, "correlation_id": request.correlation_id,
            "template": request.template_id, "version": request.template_version, "model": self.settings.ollama_model,
            "attempt": attempts, "validation": "passed" if error is None else "failed",
            "retry_reason": error, "budget": self.budget.snapshot(), "duration_ms": int((perf_counter()-started)*1000)}))
