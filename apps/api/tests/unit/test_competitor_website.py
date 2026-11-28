from uuid import uuid4

import pytest
from pydantic import HttpUrl

from app.application.competitor_overview import website_is_sourced
from app.domain.competitor_overview import ProfileSource


@pytest.mark.parametrize(
    ("website", "source_url", "excerpt", "supported"),
    [
        ("https://www.alpha.example/", "https://alpha.example/", "", True),
        ("https://alpha.example/", "https://www.alpha.example/", "", True),
        ("https://www.alpha.example/", "https://news.example/", "打开alpha.example", True),
        ("https://alpha.example/", "https://news.example/", "官网 HTTPS://ALPHA.EXAMPLE/", True),
        ("https://alpha.example/", "https://alpha.example.evil.test/", "", False),
        ("https://alpha.example/", "https://news.example/alpha.example", "", False),
        ("https://alpha.example/", "https://news.example/", "notalpha.example", False),
        ("https://alpha.example/", "https://news.example/", "alpha.example.evil.test", False),
    ],
)
def test_website_matches_source_domains_without_www_or_substring_confusion(
    website, source_url, excerpt, supported
):
    source = ProfileSource(id=uuid4(), title="Synthetic source", url=source_url, excerpt=excerpt)
    assert website_is_sourced(HttpUrl(website), [source]) is supported
