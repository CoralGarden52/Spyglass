from collections import Counter
from typing import Any

SENTIMENTS = ("positive", "negative", "neutral", "mixed")


def aggregate_reviews(rows: list[dict[str, Any]]) -> dict[str, Any]:
    unique = {row["fingerprint"]: row for row in rows}
    count = len(unique)
    overall = Counter(row["overall_sentiment"] for row in unique.values())
    aspects: dict[str, dict[str, int]] = {}
    for row in unique.values():
        seen = set()
        for aspect in row["aspects"]:
            marker = (aspect["aspect_key"], aspect["sentiment"], aspect.get("opinion_span", ""))
            if marker in seen:
                continue
            seen.add(marker)
            values = aspects.setdefault(
                aspect["aspect_key"], {**dict.fromkeys(SENTIMENTS, 0), "denominator": 0}
            )
            values[aspect["sentiment"]] += 1
            values["denominator"] += 1
    return {
        "sample_count": count,
        "overall": {
            s: {"count": overall[s], "ratio": overall[s] / count if count else None}
            for s in SENTIMENTS
        },
        "aspects": aspects,
        "platforms": sorted({str(r.get("source_platform", "unknown")) for r in unique.values()}),
        "bias_notice": (
            "仅代表可访问来源中的去重样本；公开评论存在平台、语言和自选择偏差，不代表全部用户。"
        ),
    }


def summarize_samples(
    samples: list[dict[str, Any]], observations: list[dict[str, Any]]
) -> dict[str, Any]:
    """Current classifications only; unclassified samples stay in every denominator."""
    classified = {row["fingerprint"]: row for row in observations}

    def distribution(group: list[dict[str, Any]]) -> dict[str, Any]:
        current = [
            classified[row["fingerprint"]] for row in group if row["fingerprint"] in classified
        ]
        result = aggregate_reviews(current)
        result["classified_count"] = result["sample_count"]
        result["sample_count"] = len(group)
        result["unclassified_count"] = len(group) - result["classified_count"]
        for value in result["overall"].values():
            value["ratio"] = value["count"] / len(group) if group else None
        return result

    result = distribution(samples)
    result["samples"] = [
        {
            **{key: value for key, value in sample.items() if key != "classification"},
            "overall_sentiment": classified.get(sample["fingerprint"], {}).get("overall_sentiment"),
        }
        for sample in samples
    ]
    for field, label in [("competitor_name", "by_competitor"), ("source_platform", "by_platform")]:
        groups: dict[str, list[dict[str, Any]]] = {}
        for sample in samples:
            groups.setdefault(sample[field], []).append(sample)
        result[label] = {name: distribution(group) for name, group in groups.items()}
    return result
