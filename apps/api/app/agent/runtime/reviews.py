"""Literal review admission and source attribution, before sentiment classification."""

import re
import unicodedata
from typing import Any
from urllib.parse import urlsplit

from app.agent.runtime.contracts import ReviewDraft
from app.infrastructure.research_store import digest


def mentions_product(name: str, text: str) -> bool:
    name = unicodedata.normalize("NFKC", name).strip()
    text = unicodedata.normalize("NFKC", text)
    tokens = re.findall(r"\w+", name)
    if not tokens:
        return False
    pattern = r"[\W_]*".join(re.escape(token) for token in tokens)
    if name[0].isascii() and name[0].isalnum():
        pattern = r"(?<![a-z0-9])" + pattern
    if name[-1].isascii() and name[-1].isalnum():
        pattern += r"(?![a-z0-9])"
    return re.search(pattern, text, flags=re.IGNORECASE) is not None


def literal_span(text: str, quote: str) -> tuple[int, int] | None:
    tokens = quote.split()
    if not tokens:
        return None
    match = re.search(r"\s+".join(re.escape(token) for token in tokens), text)
    return match.span() if match else None


def review_platform(url: str) -> str:
    host = (urlsplit(url).hostname or "").casefold().removeprefix("www.")
    platforms = {
        "news.ycombinator.com": "Hacker News",
        "reddit.com": "Reddit",
        "zhihu.com": "知乎",
        "bilibili.com": "B站",
        "douyin.com": "抖音",
        "xiaohongshu.com": "小红书",
        "weibo.com": "微博",
        "weibo.cn": "微博",
        "x.com": "X",
        "twitter.com": "X",
        "g2.com": "G2",
        "capterra.com": "Capterra",
        "trustpilot.com": "Trustpilot",
        "github.com": "GitHub",
        "apps.apple.com": "App Store",
        "play.google.com": "Google Play",
    }
    for domain, label in platforms.items():
        if host == domain or host.endswith("." + domain):
            return label
    return host


def admit_review(
    review: ReviewDraft, source: dict[str, Any], competitors: list[str]
) -> dict[str, Any] | None:
    names = {name.strip().casefold(): name for name in competitors}
    name = names.get(review.competitor_name.strip().casefold())
    if (
        name is None
        or source["category"] not in {"review", "product"}
        or source["origin"] not in {"search_content", "web_fetch"}
        or review.source_kind not in {"individual_review", "user_post"}
    ):
        return None
    span = literal_span(source["excerpt"], review.quote)
    if span is None:
        return None
    quote = source["excerpt"][span[0] : span[1]]
    context = None
    if review.context_quote:
        context_span = literal_span(source["excerpt"], review.context_quote)
        if context_span is None or not (context_span[0] <= span[0] < span[1] <= context_span[1]):
            return None
        context = source["excerpt"][context_span[0] : context_span[1]]
    mentioned = [product for product in competitors if mentions_product(product, quote)]
    if name not in mentioned:
        # A search target is not proof that every comment on a comparison page is about it.
        context_names = [
            product for product in competitors if mentions_product(product, context or "")
        ]
        if mentioned or context_names != [name]:
            return None
    published = review.published_at
    if published is not None:
        variants = {published.isoformat(), published.isoformat().replace("+00:00", "Z")}
        if published.tzinfo is None or not any(value in (context or quote) for value in variants):
            published = None
    fingerprint = digest(
        [name.casefold(), " ".join(unicodedata.normalize("NFKC", quote).casefold().split())]
    )
    return {
        **review.model_dump(mode="json"),
        "competitor_name": name,
        "quote": quote,
        "context_quote": context,
        "source_platform": review_platform(source["url"]),
        "source_url": source["url"],
        "source_span": {"start": span[0], "end": span[1]},
        "published_at": published.isoformat() if published else None,
        "fingerprint": fingerprint,
    }
