"""Only project structured facts onto a competitor when evidence identifies it."""

from typing import Any


def attributed_analysis(
    analysis: dict[str, Any], evidence_ids: set[str], competitor_name: str
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in analysis.items():
        if not isinstance(value, list):
            continue
        facts = []
        for item in value:
            if not isinstance(item, dict):
                continue
            owner = item.get("competitor_name")
            if owner and str(owner).strip().casefold() != competitor_name.strip().casefold():
                continue
            refs = {str(ref) for ref in item.get("evidence_ids", [])}
            if item.get("evidence_id"):
                refs.add(str(item["evidence_id"]))
            if refs & evidence_ids:
                facts.append(item)
        if facts:
            result[key] = facts
    return result
