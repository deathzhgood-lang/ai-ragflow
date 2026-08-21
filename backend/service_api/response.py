import re


PATTERNS = (
    re.compile(r"\b(?:sk|api)[-_][A-Za-z0-9_-]{12,}\b", re.IGNORECASE),
    re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[^\s]+"),
    re.compile(r"(?i)(password|secret|token)\s*[=:]\s*[^\s,;]+"),
)


def redact_excerpt(text: str) -> str:
    """Final-output guard; ingestion-time sanitization remains authoritative."""
    result = text
    for pattern in PATTERNS:
        result = pattern.sub(
            lambda match: f"{match.group(1) if match.lastindex else ''}[REDACTED]",
            result,
        )
    return result

