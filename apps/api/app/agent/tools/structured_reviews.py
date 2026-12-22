"""Read published JSON-LD feedback without executing scripts or expanding aggregates."""

import json
from html.parser import HTMLParser
from typing import Any


class ReviewExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.active = False
        self.buffer: list[str] = []
        self.reviews: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script" and dict(attrs).get("type") == "application/ld+json":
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
            value = json.loads("".join(self.buffer))
        except (json.JSONDecodeError, RecursionError):
            return
        self.collect(value)

    def collect(self, value: Any, product: str | None = None, depth: int = 0) -> None:
        if depth > 12 or len(self.reviews) >= 50:
            return
        if isinstance(value, list):
            for child in value:
                self.collect(child, product, depth + 1)
        elif isinstance(value, dict):
            kinds = value.get("@type", [])
            kinds = kinds if isinstance(kinds, list) else [kinds]
            if "Product" in kinds or "SoftwareApplication" in kinds:
                product = value.get("name") if isinstance(value.get("name"), str) else product
            if "Review" in kinds or "Comment" in kinds:
                item = value.get("itemReviewed")
                if isinstance(item, dict) and isinstance(item.get("name"), str):
                    product = item["name"]
                text = value.get("reviewBody") if "Review" in kinds else value.get("text")
                if isinstance(text, str) and len(text.strip()) >= 5:
                    lines = [f"用户评价记录 {len(self.reviews) + 1}"]
                    if product:
                        lines.append("产品：" + product)
                    lines.append("原文：" + text[:2000])
                    if isinstance(value.get("datePublished"), str):
                        lines.append("发布日期：" + value["datePublished"])
                    self.reviews.append("\n".join(lines))
            for child in value.values():
                if isinstance(child, (dict, list)):
                    self.collect(child, product, depth + 1)
