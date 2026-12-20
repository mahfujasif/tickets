import re


def redact(text: str) -> str:
    return re.sub(
        r"""(?i)\b(password|passwd|token|api[_-]?key|authorization|secret|client[_-]?secret|access[_-]?token|refresh[_-]?token)["']?\s*[:=]\s*(?:Bearer\s+|Basic\s+)?(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;]+)""",
        r"\1=[REDACTED]", text,
    )
