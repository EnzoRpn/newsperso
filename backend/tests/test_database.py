"""Tests du stockage SQLite."""

from datetime import datetime
from zoneinfo import ZoneInfo

from app.database import (
    get_edition,
    init_db,
    latest_edition_date,
    list_editions,
    save_edition,
    today_key,
)
from app.llm import Digest, DigestItem


def _digest(headline: str = "Journée dense.") -> Digest:
    return Digest(
        headline=headline,
        essential=["Un.", "Deux.", "Trois."],
        items=[
            DigestItem(
                topic="Économie",
                title="BCE : tensions sur les taux",
                summary="La BCE a signalé des tensions.",
                source_name="Le Monde",
                source_url="https://example.com/bce",
            ),
            DigestItem(
                topic="Géopolitique & diplomatie",
                title="Sommet européen",
                summary="Les dirigeants se sont accordés.",
                source_name="The Guardian",
                source_url="https://example.org/summit",
            ),
        ],
        explain_title="Qu'est-ce qu'un taux directeur ?",
        explain_body="Le taux auquel une banque centrale prête aux banques.",
    )


def test_save_list_get_roundtrip(tmp_path) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    edition_id = save_edition(db, _digest(), "# Markdown", "ollama", "mistral")

    editions = list_editions(db)
    assert len(editions) == 1
    assert editions[0]["id"] == edition_id
    assert editions[0]["items_count"] == 2

    edition = get_edition(db, edition_id)
    assert edition["headline"] == "Journée dense."
    assert edition["essential"] == ["Un.", "Deux.", "Trois."]
    assert edition["markdown"] == "# Markdown"
    assert len(edition["items"]) == 2
    assert edition["items"][0]["source_url"] == "https://example.com/bce"


def test_same_day_edition_is_replaced(tmp_path) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    first_id = save_edition(db, _digest("Première"), "# A", "ollama", "mistral")
    second_id = save_edition(
        db, _digest("Seconde"), "# B", "mistral", "mistral-medium-latest"
    )

    assert first_id == second_id
    editions = list_editions(db)
    assert len(editions) == 1
    edition = get_edition(db, second_id)
    assert edition["headline"] == "Seconde"
    assert edition["provider"] == "mistral"
    assert len(edition["items"]) == 2


def test_get_missing_edition(tmp_path) -> None:
    db = tmp_path / "test.db"
    init_db(db)
    assert get_edition(db, 42) is None
    assert latest_edition_date(db) is None


def test_today_key_format() -> None:
    key = today_key("Europe/Paris")
    datetime.strptime(key, "%Y-%m-%d")
    paris_now = datetime.now(ZoneInfo("Europe/Paris"))
    assert key == paris_now.strftime("%Y-%m-%d")


def _backdate(db_path, edition_id: int, edition_date: str) -> None:
    import sqlite3

    connection = sqlite3.connect(db_path)
    connection.execute(
        "UPDATE editions SET edition_date = ? WHERE id = ?", (edition_date, edition_id)
    )
    connection.commit()
    connection.close()


def test_recent_headlines_excludes_today(tmp_path) -> None:
    from datetime import timedelta

    from app.database import recent_headlines, today_key

    db = tmp_path / "test.db"
    init_db(db)
    edition_id = save_edition(db, _digest(), "# Markdown", "ollama", "mistral")

    assert recent_headlines(db, days=2) == []

    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    _backdate(db, edition_id, yesterday)
    headlines = recent_headlines(db, days=2)
    assert "BCE : tensions sur les taux" in headlines
    assert "Sommet européen" in headlines

    assert today_key("Europe/Paris") >= yesterday


def test_recent_headlines_cutoff(tmp_path) -> None:
    from datetime import timedelta

    from app.database import recent_headlines

    db = tmp_path / "test.db"
    init_db(db)
    edition_id = save_edition(db, _digest(), "# Markdown", "ollama", "mistral")

    old_date = (datetime.now() - timedelta(days=5)).strftime("%Y-%m-%d")
    _backdate(db, edition_id, old_date)
    assert recent_headlines(db, days=2) == []
    assert recent_headlines(db, days=0) == []


def test_search_editions_roundtrip(tmp_path) -> None:
    from app.database import search_editions

    db = tmp_path / "test.db"
    init_db(db)
    edition_id = save_edition(db, _digest(), "# Markdown", "ollama", "mistral")

    results = search_editions(db, "tensions BCE")
    assert results
    assert results[0]["id"] == edition_id
    assert results[0]["headline"]
    assert results[0]["excerpt"]

    assert search_editions(db, "motinexistantaucunendroit") == []


def test_search_editions_edge_cases(tmp_path) -> None:
    from app.database import search_editions

    db = tmp_path / "test.db"
    init_db(db)
    save_edition(db, _digest(), "# Markdown", "ollama", "mistral")

    assert search_editions(db, "") == []
    assert search_editions(db, "   ") == []
    assert search_editions(db, "\"' OR 1=1 --") == []
    assert search_editions(db, "tensions") or search_editions(db, "taux")


def test_record_and_list_errors(tmp_path) -> None:
    from app.database import recent_errors, record_error

    db = tmp_path / "test.db"
    init_db(db)

    assert recent_errors(db) == []

    for index in range(7):
        record_error(db, f"erreur {index}")
    errors = recent_errors(db)

    assert len(errors) == 5
    assert errors[0]["message"] == "erreur 6"
    assert errors[-1]["message"] == "erreur 2"
    assert errors[0]["created_at"]


def test_init_db_migrates_items_columns(tmp_path) -> None:
    import sqlite3

    from app.database import ITEM_COLUMNS_MIGRATIONS

    db = tmp_path / "test.db"
    connection = sqlite3.connect(db)
    connection.executescript(
        """
        CREATE TABLE editions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            edition_date TEXT NOT NULL UNIQUE,
            created_at TEXT NOT NULL,
            headline TEXT NOT NULL,
            essential TEXT NOT NULL,
            explain_title TEXT NOT NULL,
            explain_body TEXT NOT NULL,
            markdown TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL
        );
        CREATE TABLE items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            edition_id INTEGER NOT NULL REFERENCES editions(id) ON DELETE CASCADE,
            position INTEGER NOT NULL,
            topic TEXT NOT NULL,
            title TEXT NOT NULL,
            summary TEXT NOT NULL,
            source_name TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT ''
        );
        """
    )
    connection.commit()
    connection.close()

    init_db(db)

    connection = sqlite3.connect(db)
    columns = {row[1] for row in connection.execute("PRAGMA table_info(items)")}
    connection.close()
    for statement in ITEM_COLUMNS_MIGRATIONS:
        assert statement.split()[5] in columns


def test_save_edition_stores_source_summary(tmp_path) -> None:
    from app.database import get_edition, get_item

    db = tmp_path / "test.db"
    init_db(db)
    digest = _digest()
    edition_id = save_edition(
        db,
        digest,
        "# Markdown",
        "ollama",
        "mistral",
        source_summaries={"https://example.com/bce": "Dépêche complète."},
    )
    edition = get_edition(db, edition_id)
    assert edition["items"][0]["source_summary"] == "Dépêche complète."
    assert edition["items"][1]["source_summary"] == ""
    assert edition["items"][0]["article"] == ""

    item = get_item(db, edition["items"][0]["id"])
    assert item["title"] == "BCE : tensions sur les taux"
    assert item["edition_id"] == edition_id


def test_save_and_get_indicators(tmp_path) -> None:
    from app.database import get_edition

    db = tmp_path / "test.db"
    init_db(db)
    indicators = [
        {
            "symbol": "USD",
            "label": "Dollar US (EUR/USD)",
            "kind": "change",
            "value": 1.0801,
            "change_pct": 0.01,
            "source": "Banque centrale européenne (Frankfurter)",
        }
    ]
    edition_id = save_edition(
        db, _digest(), "# Markdown", "ollama", "mistral", indicators=indicators
    )
    assert get_edition(db, edition_id)["indicators"] == indicators

    replacement = save_edition(
        db, _digest("Nouvelle"), "# Markdown 2", "ollama", "mistral"
    )
    assert get_edition(db, replacement)["indicators"] == []


def test_update_item_article(tmp_path) -> None:
    from app.database import get_edition, get_item, update_item_article

    db = tmp_path / "test.db"
    init_db(db)
    edition_id = save_edition(db, _digest(), "# Markdown", "ollama", "mistral")
    edition = get_edition(db, edition_id)
    item_id = edition["items"][0]["id"]

    assert update_item_article(db, 9999, "texte") is False

    assert update_item_article(db, item_id, "Paragraphe un.\n\nParagraphe deux.")
    item = get_item(db, item_id)
    assert item["article"] == "Paragraphe un.\n\nParagraphe deux."
    updated = get_edition(db, edition_id)
    assert updated["items"][0]["article"] == "Paragraphe un.\n\nParagraphe deux."


def test_region_roundtrip(tmp_path) -> None:
    from app.database import get_edition, get_item

    db = tmp_path / "test.db"
    init_db(db)
    digest = _digest()
    digest.items[0].region = "France"
    edition_id = save_edition(db, digest, "# Markdown", "ollama", "mistral")

    edition = get_edition(db, edition_id)
    assert edition["items"][0]["region"] == "France"
    assert edition["items"][1]["region"] == "Monde"
    item = get_item(db, edition["items"][0]["id"])
    assert item["region"] == "France"
