import asyncio
import ipaddress
import json
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.robotparser import RobotFileParser

import httpx

from app.agent.tools.structured_reviews import ReviewExtractor
from app.infrastructure.providers.chat import bounded_body


def validate_search_url(value: str) -> httpx.URL:
    """Validate search-result URL syntax and literal IPs without local DNS resolution."""
    try:
        url = httpx.URL(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.username
            or url.password
            or url.port not in {None, 80, 443}
        ):
            raise ValueError("unsafe_url")
        host = url.host.rstrip(".").casefold()
        if host == "localhost" or host.endswith((".local", ".internal")):
            raise ValueError("unsafe_address")
        try:
            if not ipaddress.ip_address(url.host).is_global:
                raise ValueError("unsafe_address")
        except ValueError as exc:
            if str(exc) == "unsafe_address":
                raise
        return url
    except (httpx.InvalidURL, OSError):
        raise ValueError("url_unavailable") from None


async def validate_url(value: str) -> tuple[httpx.URL, str]:
    try:
        url = httpx.URL(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.username
            or url.password
            or url.port not in {None, 80, 443}
        ):
            raise ValueError("unsafe_url")
        try:
            addresses = [str(ipaddress.ip_address(url.host))]
        except ValueError:
            async with asyncio.timeout(3):
                records = await asyncio.get_running_loop().getaddrinfo(
                    url.host,
                    url.port or (443 if url.scheme == "https" else 80),
                    type=socket.SOCK_STREAM,
                )
            addresses = [str(item[4][0]) for item in records]
        if not addresses or any(not ipaddress.ip_address(ip).is_global for ip in addresses):
            raise ValueError("unsafe_address")
        return url, addresses[0]
    except (httpx.InvalidURL, OSError, TimeoutError):
        raise ValueError("url_unavailable") from None


_ALWAYS_IGNORED_TAGS = frozenset({"script", "style", "noscript", "svg", "template"})
_BOILERPLATE_TAGS = frozenset({"nav", "header", "footer", "aside"})
_BOILERPLATE_ROLES = frozenset({"navigation", "banner", "contentinfo", "complementary"})


class TextExtractor(HTMLParser):
    def __init__(self, *, strip_boilerplate: bool = True) -> None:
        super().__init__()
        self.strip_boilerplate = strip_boilerplate
        self.ignored_stack: list[str] = []
        self.parts: list[str] = []

    def _is_ignored(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        if tag in _ALWAYS_IGNORED_TAGS:
            return True
        if not self.strip_boilerplate:
            return False
        if tag in _BOILERPLATE_TAGS:
            return True
        attr_map = {k.lower(): (v or "").lower() for k, v in attrs}
        if "hidden" in attr_map or attr_map.get("aria-hidden") == "true":
            return True
        return attr_map.get("role") in _BOILERPLATE_ROLES

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_lower = tag.lower()
        if self.ignored_stack or self._is_ignored(tag_lower, attrs):
            if tag_lower not in {
                "area",
                "base",
                "br",
                "col",
                "embed",
                "hr",
                "img",
                "input",
                "link",
                "meta",
                "param",
                "source",
                "track",
                "wbr",
            }:
                self.ignored_stack.append(tag_lower)

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        if tag_lower in self.ignored_stack:
            idx = len(self.ignored_stack) - 1 - self.ignored_stack[::-1].index(tag_lower)
            del self.ignored_stack[idx:]

    def handle_data(self, data: str) -> None:
        if self.ignored_stack:
            return
        cleaned = " ".join(data.split())
        if cleaned and (not self.parts or self.parts[-1] != cleaned):
            self.parts.append(cleaned)


class OfferExtractor(HTMLParser):
    """Preserve published structured offers without executing page scripts."""

    def __init__(self) -> None:
        super().__init__()
        self.active = False
        self.buffer: list[str] = []
        self.offers: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("type", "") == "application/ld+json":
            self.active = True
            self.buffer = []

    def handle_data(self, data: str) -> None:
        if self.active:
            self.buffer.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag != "script" or not self.active:
            return
        self.active = False
        try:
            data = json.loads("".join(self.buffer))
        except (json.JSONDecodeError, RecursionError):
            return
        self.collect(data)

    def collect(self, value: Any, product: str | None = None, depth: int = 0) -> None:
        if depth > 12:
            return
        if isinstance(value, list):
            for item in value:
                self.collect(item, product, depth + 1)
        elif isinstance(value, dict):
            kinds = value.get("@type", [])
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if "Product" in kinds or "SoftwareApplication" in kinds:
                product = value.get("name") if isinstance(value.get("name"), str) else product
            fields = {
                key: value[key]
                for key in (
                    "name",
                    "price",
                    "lowPrice",
                    "highPrice",
                    "priceCurrency",
                    "unitText",
                    "billingDuration",
                    "billingIncrement",
                    "referenceQuantity",
                    "priceValidUntil",
                    "eligibleRegion",
                    "url",
                )
                if key in value
            }
            if any(
                kind in kinds
                for kind in {
                    "Offer",
                    "AggregateOffer",
                    "PriceSpecification",
                    "UnitPriceSpecification",
                }
            ) and any(key in fields for key in ("price", "lowPrice", "highPrice")):
                self.offers.append({"product": product, **fields})
            for child in value.values():
                if isinstance(child, (dict, list)):
                    self.collect(child, product, depth + 1)


def _decode_html(data: bytes, content_type: str) -> str:
    """Decode HTML bytes with charset hint and CJK fallback to avoid replacement-char garbling."""
    charset = ""
    for part in content_type.split(";")[1:]:
        key, _, value = part.strip().partition("=")
        if key.lower() == "charset" and value:
            charset = value.strip().strip("\"'")
            break
    candidates = [charset] if charset else []
    candidates.extend(["utf-8", "gb18030", "gbk"])
    best_text = ""
    best_bad: int | None = None
    for encoding in dict.fromkeys(c.lower() for c in candidates if c):
        try:
            text = data.decode(encoding, errors="strict")
            return text
        except (LookupError, UnicodeDecodeError):
            try:
                text = data.decode(encoding, errors="replace")
            except LookupError:
                continue
            bad = text.count("\ufffd")
            if best_bad is None or bad < best_bad:
                best_text, best_bad = text, bad
    return best_text or data.decode("utf-8", errors="replace")


class MetaDescriptionExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.description = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "meta" or self.description:
            return
        attr_map = {k.lower(): (v or "").strip() for k, v in attrs}
        if (
            attr_map.get("name", "").lower() in {"description", "og:description"}
            or attr_map.get("property", "").lower() == "og:description"
        ):
            content = attr_map.get("content", "")
            if content:
                self.description = " ".join(content.split())


def extract_readable_text(html: str, limit: int = 14000) -> str:
    extractor = TextExtractor(strip_boilerplate=True)
    extractor.feed(html)
    if not extractor.parts:
        extractor = TextExtractor(strip_boilerplate=False)
        extractor.feed(html)
    structured = OfferExtractor()
    structured.feed(html)
    reviews = ReviewExtractor()
    reviews.feed(html)
    body = "\n".join(extractor.parts)
    if len(body) < 300:
        meta = MetaDescriptionExtractor()
        meta.feed(html)
        if meta.description and meta.description not in body:
            body = (meta.description + "\n" + body).strip()
    feedback = (
        "页面结构化用户评价（JSON-LD）：\n" + "\n\n".join(reviews.reviews)[:4000] + "\n页面正文：\n"
        if reviews.reviews
        else ""
    )
    offers = (
        "页面结构化报价（JSON-LD）：\n"
        + json.dumps(structured.offers, ensure_ascii=False, separators=(",", ":"))[:4000]
        + "\n页面正文：\n"
        if structured.offers
        else ""
    )
    return (offers + feedback + body)[:limit]


class SafeFetcher:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    async def request(self, value: str, check_robots: bool = False) -> tuple[str, str, int]:
        # Pin the validated IP. Host and TLS SNI keep original hostname validation;
        # DNS is never resolved a second time by the HTTP transport.
        for _ in range(4):
            url, ip = await validate_url(value)
            if check_robots:
                await self.allowed(str(url))
            async with self.client.stream(
                "GET",
                url.copy_with(host=ip),
                headers={"Host": url.host, "User-Agent": "SpyglassBot/0.1"},
                extensions={"sni_hostname": url.host},
                follow_redirects=False,
            ) as response:
                if response.status_code in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError("invalid_redirect")
                    value = str(url.join(location))
                    continue
                if response.status_code == 404:
                    return "", str(url), 404
                if response.status_code != 200:
                    raise ValueError("web_http_error")
                raw_ct = response.headers.get("content-type", "")
                kind = raw_ct.split(";")[0].strip().lower()
                if kind not in {
                    "text/html",
                    "text/plain",
                    "text/markdown",
                    "application/xhtml+xml",
                }:
                    raise ValueError("unsupported_media")
                data = await bounded_body(response, 1_000_000)
                return _decode_html(data, raw_ct), str(url), response.status_code
        raise ValueError("redirect_limit")

    async def fetch(self, value: str) -> dict[str, str]:
        async with asyncio.timeout(15):
            html, canonical, status = await self.request(value, check_robots=True)
            if status != 200:
                raise ValueError("page_not_found")
            return {"url": canonical, "text": extract_readable_text(html)}

    async def allowed(self, value: str) -> None:
        url, _ = await validate_url(value)
        robots_url = str(url.copy_with(path="/robots.txt", query=None, fragment=None))
        robots, _, status = await self.request(robots_url)
        parser = RobotFileParser()
        parser.parse(robots.splitlines() if status == 200 else [])
        if status == 200 and not parser.can_fetch("SpyglassBot", value):
            raise ValueError("robots_disallowed")
