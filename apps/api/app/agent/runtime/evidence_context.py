"""Rank and extract evidence for model input without modifying stored sources."""

import json
import re
from datetime import UTC, datetime
from typing import Any

from app.agent.runtime.contracts import ROLE_TOKEN_BUDGETS, Role
from app.infrastructure.chunking import chunk_text


def _terms(text: str) -> set[str]:
    """Case-fold words and use Han bigrams without a tokenizer/model dependency."""
    terms: set[str] = set()
    for word in re.findall(r"[\u3400-\u9fff]+|[^\W_\u3400-\u9fff]+", text.casefold()):
        if len(word) > 1 and "\u3400" <= word[0] <= "\u9fff":
            terms.update(word[i : i + 2] for i in range(len(word) - 1))
        else:
            terms.add(word)
    return terms


def _overlap(text: str, query: set[str]) -> float:
    return len(_terms(text) & query) / len(query) if query else 0.0


def _published(row: dict[str, Any]) -> datetime | None:
    value = row.get("search_scores", {}).get("date")
    if not value:
        return None
    try:
        published = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return published.replace(tzinfo=UTC) if published.tzinfo is None else published.astimezone(UTC)


def _score(row: dict[str, Any], query: set[str], newest: datetime | None) -> float:
    scores = row.get("search_scores", {})
    confidence = scores.get("source_confidence")
    if confidence is None:
        rerank, authority = scores.get("rerank_score"), scores.get("authority")
        # Unknown native components contribute no ranking bonus, not a stored zero score.
        confidence = (0.7 * rerank / 3 if rerank is not None else 0.0) + (
            0.3 * authority / 4 if authority is not None and authority >= 0 else 0.0
        )
    published = _published(row)
    # Anchor to the newest candidate, so identical inputs rank identically on later runs.
    freshness = (
        1 / (1 + (newest - published).total_seconds() / (365 * 86400))
        if newest is not None and published is not None
        else 0.0
    )
    origin = 1.0 if row.get("origin") in {"web_fetch", "search_content"} else 0.0
    lexical = _overlap(str(row["excerpt"]), query)
    return 0.45 * lexical + 0.4 * float(confidence) + 0.1 * origin + 0.05 * freshness


def _row_bytes(row: dict[str, Any]) -> int:
    # Match ChatProvider's JSON encoding, including metadata and a list separator.
    return len(json.dumps(row, ensure_ascii=False, default=str).encode("utf-8")) + 2


def _compress(
    row: dict[str, Any], query: set[str], max_chars: int = 2000, max_bytes: int | None = None
) -> dict[str, Any] | None:
    text = str(row["excerpt"])
    whole = {**row, "context_excerpt_compressed": False}
    if len(text) <= max_chars and (max_bytes is None or _row_bytes(whole) <= max_bytes):
        return whole
    size = min(600, max_chars)
    if max_bytes is not None:
        overhead = _row_bytes(
            {
                **row,
                "excerpt": "",
                "context_excerpt_compressed": True,
                "context_excerpt_spans": [{"start": 0, "end": 1}],
            }
        )
        if max_bytes <= overhead:
            return None
        size = min(size, max(1, (max_bytes - overhead) // 3))
    while size:
        spans = []
        cursor = 0
        for chunk in chunk_text(text, size=size, overlap=0):
            start = text.index(chunk, cursor)
            spans.append({"start": start, "end": start + len(chunk)})
            cursor = start + len(chunk)
        spans.sort(key=lambda s: (-_overlap(text[s["start"] : s["end"]], query), s["start"]))
        selected: list[dict[str, int]] = []
        result = None
        for span in spans:
            ordered = sorted([*selected, span], key=lambda s: s["start"])
            excerpt = "\n\n".join(text[s["start"] : s["end"]] for s in ordered)
            candidate = {
                **row,
                "excerpt": excerpt,
                "context_excerpt_compressed": True,
                # Offsets refer to the original excerpt under this row's unchanged evidence ID.
                "context_excerpt_spans": ordered,
            }
            if len(excerpt) <= max_chars and (
                max_bytes is None or _row_bytes(candidate) <= max_bytes
            ):
                selected, result = ordered, candidate
        if result is not None:
            return result
        size //= 2
    return None


def evidence_context(
    rows: list[dict[str, Any]], role: Role, query: str = "", budget: int | None = None
) -> list[dict[str, Any]]:
    """Cover every group, then spend remaining estimated tokens in relevance order.

    Budget covers the serialized evidence list (UTF-8 bytes / 3), not the full prompt
    or output. It defaults to the role's token allocation. If even group metadata
    and one-character extracts cannot fit, fail explicitly instead of losing coverage.
    """
    tokens = ROLE_TOKEN_BUDGETS[role] if budget is None else budget
    if tokens <= 0:
        raise ValueError("evidence_context_budget_must_be_positive")
    eligible = [
        row for row in rows if role != "normalizer" or row.get("category") in {"review", "product"}
    ]
    if not eligible:
        return []
    terms = _terms(query)
    newest = max((date for row in eligible if (date := _published(row)) is not None), default=None)
    ranked = sorted(eligible, key=lambda row: (-_score(row, terms, newest), str(row["id"])))
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for row in ranked:
        name = str((row.get("locator") or {}).get("competitor_name") or "")
        groups.setdefault((name, str(row.get("category", ""))), row)

    remaining = tokens * 3 - 2  # JSON list brackets; each row cost includes its separator.
    minimum_chars = 80
    while True:
        minimum = [_compress(row, terms, minimum_chars) for row in groups.values()]
        assert all(row is not None for row in minimum)
        reserved = sum(_row_bytes(row) for row in minimum if row is not None)
        if reserved <= remaining:
            break
        if minimum_chars == 1:
            raise ValueError("evidence_context_budget_insufficient_for_coverage")
        minimum_chars = max(1, minimum_chars // 2)

    selected: dict[str, dict[str, Any]] = {}
    for row, floor in zip(groups.values(), minimum, strict=True):
        assert floor is not None
        selected[str(row["id"])] = floor
    remaining -= reserved
    # Spend extras globally by relevance, including richer extracts for group leaders.
    for row in ranked:
        key = str(row["id"])
        previous = selected.get(key)
        allowance = remaining + (_row_bytes(previous) if previous is not None else 0)
        expanded = _compress(row, terms, max_bytes=allowance)
        if expanded is not None:
            selected[key] = expanded
            remaining = allowance - _row_bytes(expanded)
    return list(selected.values())
