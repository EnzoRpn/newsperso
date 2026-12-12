"""Tests du ruban d'information continu (tape)."""

import httpx
import pytest
from app.database import get_tape, init_db, save_tape
from app.feeds import FeedItem, parse_feed
from app.tape import (
    TAPE_ITEMS_PER_FEED,
    categorize,
    corroboration_counts,
    fetch_tape,
)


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
    assert all(item.category == "Monde" for item in items)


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
    assert set(row) == {
        "source",
        "title",
        "url",
        "published_at",
        "category",
        "sources_count",
    }
    assert row["sources_count"] == 1


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("La Bourse de Paris clôture en hausse, le CAC 40 gagne 1 %", "Marchés"),
        ("Wall Street finit en forte baisse, le pétrole recule", "Marchés"),
        ("La BCE relève ses taux directeurs face à l'inflation", "Éco"),
        ("Le déficit public français se creuse, alerte du FMI", "Éco"),
        ("L'OTAN annonce de nouvelles sanctions contre Moscou", "Géopolitique"),
        ("Cessez-le-feu négocié sous l'égide de l'ONU", "Géopolitique"),
        ("Un festival de musique attire des milliers de visiteurs", "Monde"),
        ("Victoire sportive historique pour l'équipe de France", "Monde"),
        ("L'Europe renforce sa coopération sur l'énergie", "Monde"),
        ("Nvidia shares fall further as earnings disappoint", "Marchés"),
        ("Prepare for pain if Trump pulls trigger on interest rates", "Éco"),
        (
            "North Korea calls on citizens to crowdfund warship construction",
            "Géopolitique",
        ),
        ("In 1938 a deadly wave spurred Bondi lifesavers into action", "Monde"),
        ("Australia lags behind Asian trading partners in electrification", "Monde"),
    ],
)
def test_categorize(title: str, expected: str) -> None:
    assert categorize(title) == expected


def test_corroboration_counts_groups_similar_titles() -> None:
    titles = [
        "La BCE relève ses taux directeurs",
        "La BCE relève ses taux directeurs face à l'inflation",
        "Le CAC 40 clôture en hausse",
        "Le CAC 40 termine en hausse",
        "Un festival de musique attire des milliers de visiteurs",
    ]
    counts = corroboration_counts(titles)
    assert counts == [2, 2, 2, 2, 1]


def test_corroboration_counts_handles_empty_and_duplicates() -> None:
    assert corroboration_counts([]) == []
    counts = corroboration_counts(["Pétrole en repli", "Pétrole en repli"])
    assert counts == [2, 2]


async def test_fetch_tape_sets_sources_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    feed = """<rss><channel>
        <item><title>La BCE relève ses taux directeurs</title>
          <link>https://a.example/1</link></item>
        <item><title>La BCE relève ses taux directeurs face à l'inflation</title>
          <link>https://a.example/2</link></item>
        <item><title>Un festival de musique attire la foule</title>
          <link>https://a.example/3</link></item>
      </channel></rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=feed)

    real = httpx.AsyncClient

    def factory(**kwargs):
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr("app.tape.httpx.AsyncClient", factory)
    monkeypatch.setattr("app.tape.MARKET_FEEDS", ())
    items = await fetch_tape([("https://a.example/rss", "Source A")])
    by_url = {item.url: item for item in items}
    assert by_url["https://a.example/1"].sources_count == 2
    assert by_url["https://a.example/2"].sources_count == 2
    assert by_url["https://a.example/3"].sources_count == 1


def test_save_tape_keeps_highest_sources_count(tmp_path) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    save_tape(
        db,
        [FeedItem(source="A", title="Titre", url="https://a.example/1")],
    )
    save_tape(
        db,
        [
            FeedItem(
                source="B",
                title="Titre mis à jour",
                url="https://a.example/1",
                sources_count=3,
            )
        ],
    )
    row = get_tape(db)[0]
    assert row["sources_count"] == 3
    # En cas de doublon URL, le titre d'origine est conservé mais la
    # corroboration maximale est retenue.
    assert row["title"] == "Titre"


def test_save_tape_stores_category(tmp_path) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    items = [
        FeedItem(source="A", title="La BCE décide", url="https://a.example/1"),
        FeedItem(source="A", title="Revu", url="https://a.example/1"),
    ]
    items[1].category = "Marchés"
    save_tape(db, items)
    tape = get_tape(db)
    assert len(tape) == 1
    assert tape[0]["category"] == "Marchés"
