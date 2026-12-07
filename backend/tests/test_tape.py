"""Tests du ruban d'information continu (tape)."""

import httpx
import pytest
from app.database import get_tape, init_db, save_tape
from app.feeds import FeedItem, parse_feed
from app.tape import TAPE_ITEMS_PER_FEED, fetch_tape


def _rss_with(entries: int) -> str:
    items = "".join(
        f"<item><title>Titre {index}</title><link>https://a.example/{index}</link>"
        f"<pubDate>Mon, 07 Dec 2026 1{index % 10}:00:00 GMT</pubDate></item>"
        for index in range(entries)
    )
    return f"<rss><channel>{items}</channel></rss>"


def test_parse_feed_respects_custom_limit() -> None:
    items = parse_feed(_rss_with(13), "Test", max_items=TAPE_ITEMS_PER_FEED)
    assert len(items) == TAPE_ITEMS_PER_FEED


async def test_fetch_tape_combines_and_skips_failing_feeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if "b.example" in str(request.url):
            return httpx.Response(500)
        return httpx.Response(200, text=_rss_with(3))

    real = httpx.AsyncClient

    def factory(**kwargs):
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr("app.tape.httpx.AsyncClient", factory)
    items = await fetch_tape([("https://a.example/rss", "Source A")])
    assert len(items) == 6
    assert {item.source for item in items} == {"Source A", "MarketWatch"}
    assert items[0].title == "Titre 2"


def test_save_tape_dedupes_and_prunes(tmp_path) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    items = [
        FeedItem(source="A", title="Premier", url="https://a.example/1"),
        FeedItem(source="A", title="Premier bis", url="https://a.example/1"),
        FeedItem(source="B", title="Second", url="https://b.example/2"),
        FeedItem(source="B", title="Sans URL", url=""),
    ]
    total = save_tape(db, items)
    assert total == 2
    tape = get_tape(db)
    assert [entry["url"] for entry in tape] == [
        "https://b.example/2",
        "https://a.example/1",
    ]


def test_save_tape_prunes_old_rows(tmp_path) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    items = [
        FeedItem(source="S", title=f"Titre {index}", url=f"https://s.example/{index}")
        for index in range(10)
    ]
    total = save_tape(db, items, max_rows=5)
    assert total == 5
    tape = get_tape(db, limit=10)
    assert {entry["url"] for entry in tape} == {
        f"https://s.example/{i}" for i in range(5, 10)
    }


def test_get_tape_limit_bounds(tmp_path) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    items = [
        FeedItem(source="S", title=f"Titre {index}", url=f"https://s.example/{index}")
        for index in range(8)
    ]
    save_tape(db, items)
    assert len(get_tape(db, limit=3)) == 3
    assert get_tape(db, limit=0) == get_tape(db, limit=1)


@pytest.mark.parametrize("limit", [1, 50])
def test_tape_rows_shape(tmp_path, limit: int) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    save_tape(db, [FeedItem(source="S", title="T", url="https://s.example/1")])
    row = get_tape(db, limit=limit)[0]
    assert set(row) == {"source", "title", "url", "published_at"}
