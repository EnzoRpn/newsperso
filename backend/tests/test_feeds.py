"""Tests de la collecte RSS."""

import httpx
import pytest
from app.feeds import _parse_published, fetch_feeds, parse_feed


def _client_factory(transport: httpx.MockTransport):
    real = httpx.AsyncClient

    def factory(**kwargs):
        return real(transport=transport, **kwargs)

    return factory


SAMPLE_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <item>
    <title>BCE : nouvelles tensions sur les taux</title>
    <link>https://example.com/bce</link>
    <description>La BCE a signalé des tensions.</description>
    <pubDate>Tue, 09 Dec 2025 07:00:00 GMT</pubDate>
  </item>
  <item>
    <title>Sans URL</title>
    <description>Item sans lien.</description>
  </item>
</channel></rss>"""

SAMPLE_ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Summit ends in agreement</title>
    <link href="https://example.org/summit"/>
    <summary>Delegates agreed.</summary>
    <updated>2025-12-09T08:00:00Z</updated>
  </entry>
</feed>"""


def test_parse_feed_rss() -> None:
    items = parse_feed(SAMPLE_RSS, "Test")
    assert len(items) == 2
    assert items[0].title == "BCE : nouvelles tensions sur les taux"
    assert items[0].url == "https://example.com/bce"
    assert items[0].source == "Test"
    assert items[0].published_at is not None
    assert items[1].url == ""


def test_parse_feed_atom() -> None:
    items = parse_feed(SAMPLE_ATOM, "The Guardian")
    assert len(items) == 1
    assert items[0].url == "https://example.org/summit"
    assert items[0].published == "2025-12-09T08:00:00Z"


def test_parse_feed_invalid_content() -> None:
    assert parse_feed("not xml at all", "Test") == []


def test_parse_published_formats() -> None:
    assert _parse_published("Tue, 09 Dec 2025 07:00:00 GMT") is not None
    assert _parse_published("2025-12-09T08:00:00Z") is not None
    assert _parse_published("date invalide") is None
    assert _parse_published("") is None


async def test_fetch_feeds_tolerates_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "good.example" in str(request.url):
            return httpx.Response(200, text=SAMPLE_RSS)
        return httpx.Response(503)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        "app.feeds.httpx.AsyncClient",
        _client_factory(transport),
    )

    items = await fetch_feeds(
        [
            ("https://good.example/rss.xml", "Bon"),
            ("https://bad.example/rss.xml", "Mauvais"),
        ]
    )

    assert len(items) == 2
    assert {item.source for item in items} == {"Bon"}


async def test_fetch_feeds_all_down(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(503))
    monkeypatch.setattr(
        "app.feeds.httpx.AsyncClient",
        _client_factory(transport),
    )
    assert await fetch_feeds([("https://down.example/rss.xml", "X")]) == []
