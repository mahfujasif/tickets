"""Console-only diagnostics for explicitly authorised synthetic probes.

Keep only schema vocabulary and fixed synthetic words in the response preview.
Unknown strings, keys and numeric literals are masked; no exception input or message is emitted.
"""
import json
import re

from pydantic import ValidationError


class SyntheticDiagnostics:
    def __init__(self, emit=print):
        self.emit = emit
        self.first_production_failure = None

    def event(self, event, **fields):
        self.emit(json.dumps({"diagnostic": event, **fields}, ensure_ascii=True))

    @staticmethod
    def vocabulary(schema):
        words = set("true false null json SYN-ticket SYN-target SYN-observation KB-demo synthetic ready ok PASS FAIL".split())
        if schema is not None:
            words.update(re.findall(r"[A-Za-z_][A-Za-z_0-9-]*", json.dumps(schema.model_json_schema())))
        return words

    def response(self, raw, schema=None):
        kind = "text" if isinstance(raw, str) else "list" if isinstance(raw, list) else "object" if isinstance(raw, dict) else "other"
        preview = None
        if isinstance(raw, str):
            words = self.vocabulary(schema)
            # Expose shape, punctuation and known schema vocabulary only. Mask all other tokens.
            preview = re.sub(r'[^\s{}\[\],:"`]+', lambda match: match.group() if match.group() in words else "[MASKED]", raw[:2048])
            preview = preview[:2048]
        self.event("response", content_type=kind, length=len(raw) if isinstance(raw, (str, list, dict)) else None,
                   preview=preview, truncated=isinstance(raw, str) and len(raw) > 2048)

    @classmethod
    def validation_metadata(cls, stage, exc, schema):
        """Bounded schema metadata only; never retain input values or exception messages."""
        if isinstance(exc, json.JSONDecodeError):
            return {"stage": stage, "reason": "JSONDecodeError", "line": exc.lineno, "column": exc.colno}
        if isinstance(exc, ValidationError):
            words = cls.vocabulary(schema)
            errors = exc.errors(include_url=False, include_context=False, include_input=False)
            details = [{"field": [part if isinstance(part, int) or part in words else "[MASKED]" for part in item["loc"][:8]],
                        "type": item["type"]} for item in errors[:10]]
            return {"stage": stage, "error_count": len(errors), "errors": details}
        return {"stage": stage, "reason": "duplicate_json_field_or_invalid_value"}

    def validation(self, stage, exc, schema):
        self.event("validation", **self.validation_metadata(stage, exc, schema))

    def attempt(self, template, attempts, stage, error, retryable, reason):
        self.event("attempt", template=template, attempts=attempts, stage=stage, error=error,
                   retry_eligible=retryable, retry_decision=reason)

    def semantic(self, template, rules, *, retryable=False, details=None):
        self.event("semantic", template=template, failed_rules=rules, details=details or [],
                   retry_eligible=retryable if rules else False,
                   retry_decision=("success" if not rules else "shared_gateway_retry" if retryable else "non_retryable_semantic_validation"))
