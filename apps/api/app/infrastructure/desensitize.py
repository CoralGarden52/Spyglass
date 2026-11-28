"""Redact public output copies; stored research and evidence remain unchanged."""

import re
from typing import Any

SECRET_PATTERN = re.compile(
    r"(?i)(?:bearer\s+|sk-)[\w.\-]+"
    r"|(?:api[_-]?key|access[_-]?token|secret|password)[\"']?\s*[:=]\s*[\"']?[^\s\"'\\,;}\]]+[\"']?"
    r"|(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}(?![A-Za-z0-9_-])"
    r"|(?<![A-Za-z0-9_-])[a-f0-9]{32,}(?![A-Za-z0-9_-])"
    r"|(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_+/=-]{40,}(?![A-Za-z0-9_-]))"
    r"(?=[A-Za-z0-9_+/=-]*[0-9])(?=[A-Za-z0-9_+/=-]*[a-z])"
    r"[A-Za-z0-9_+/=-]{40,}(?![A-Za-z0-9_-])"
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_REFERENCE = re.compile(
    r"(?i)(?:evidence|claim|source|report|run|thread|message)-"
    r"[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}"
)
_PHONE = re.compile(r"(?<!\d)(?:(?:\+86|0086)[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)")
_IDENTITY = re.compile(
    r"(?<![A-Za-z0-9])\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?![A-Za-z0-9])"
)
_CARD = re.compile(r"(?<![A-Za-z0-9_-])(?:\d[ -]?){12,18}\d(?![A-Za-z0-9_-])")
_SECRET_KEY = re.compile(
    r"(?i)^(?:api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|authorization)$"
)


def _card(match: re.Match[str]) -> str:
    digits = [int(c) for c in match[0] if c.isdigit()]
    checksum = sum(
        (n * 2 - 9 if n > 4 else n * 2) if i % 2 else n for i, n in enumerate(reversed(digits))
    )
    return "[bank-card]" if len(set(digits)) > 1 and checksum % 10 == 0 else match[0]


def desensitize(text: str) -> str:
    """Mask credentials, contact details, Chinese IDs and Luhn-valid card numbers."""
    text = SECRET_PATTERN.sub(
        lambda match: match[0] if _REFERENCE.fullmatch(match[0]) else "[redacted]", text
    )
    text = _EMAIL.sub("[email]", text)
    text = _PHONE.sub("[phone]", text)
    text = _IDENTITY.sub("[identity]", text)
    return _CARD.sub(_card, text)


def desensitize_data(value: Any) -> Any:
    """Copy JSON payloads, preserving machine identifiers and audit hashes."""
    if isinstance(value, str):
        return desensitize(value)
    if isinstance(value, list):
        return [desensitize_data(item) for item in value]
    if isinstance(value, dict):
        return {
            key: "[redacted]"
            if _SECRET_KEY.fullmatch(key)
            else item
            if key in {"id", "fingerprint", "digest"}
            or key.endswith(("_id", "_ids", "_hash", "_digest"))
            else desensitize_data(item)
            for key, item in value.items()
        }
    return value


def desensitize_parts(parts: list[str]) -> list[str]:
    """Handle credentials split by rich-text marks without removing those marks."""
    text = "".join(parts)
    spans = sorted(
        (match.start(), match.end())
        for pattern in (SECRET_PATTERN, _EMAIL, _PHONE, _IDENTITY, _CARD)
        for match in pattern.finditer(text)
        if desensitize(match[0]) != match[0]
    )
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    result, offset = [], 0
    for part in parts:
        end = offset + len(part)
        chunks, cursor = [], offset
        for left, right in merged:
            if left >= end or right <= offset:
                continue
            chunks.append(text[cursor : max(cursor, left)])
            if offset <= left < end:
                chunks.append(desensitize(text[left:right]))
            cursor = min(end, right)
        chunks.append(text[cursor:end])
        result.append("".join(chunks))
        offset = end
    return result
