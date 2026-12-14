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


def test_get_edition_tolerates_corrupt_json(tmp_path) -> None:
    """Un JSON essentiel/indicators corrompu ne doit pas casser la lecture."""
    import sqlite3

    db = tmp_path / "test.db"
    init_db(db)
    edition_id = save_edition(db, _digest(), "# Markdown", "ollama", "mistral")
    connection = sqlite3.connect(db)
    connection.execute(
        "UPDATE editions SET essential = '{corrompu', indicators = 'nope' WHERE id = ?",
        (edition_id,),
    )
    connection.commit()
    connection.close()

    edition = get_edition(db, edition_id)
    assert edition["essential"] == []
    assert edition["indicators"] == []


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


def test_record_error_never_stores_empty_message(tmp_path) -> None:
    from app.database import recent_errors, record_error

    db = tmp_path / "test.db"
    init_db(db)

    record_error(db, "")
    record_error(db, "   ", code="NET-TIMEOUT")
    errors = recent_errors(db)

    assert errors[0]["message"] == "erreur sans message (code : NET-TIMEOUT)"
    assert errors[0]["code"] == "NET-TIMEOUT"
    assert errors[1]["message"] == "erreur sans message (code : inconnu)"
    assert errors[1]["code"] == ""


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


def test_error_log_migration_adds_code_column(tmp_path) -> None:
    import sqlite3

    from app.database import init_db, recent_errors, record_error

    db = tmp_path / "test.db"
    connection = sqlite3.connect(db)
    connection.execute(
        """CREATE TABLE error_log (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               created_at TEXT NOT NULL,
               message TEXT NOT NULL
           )"""
    )
    connection.execute(
        "INSERT INTO error_log (created_at, message) VALUES ('2026-01-01T00:00:00', 'ancienne erreur')"
    )
    connection.commit()
    connection.close()

    init_db(db)
    record_error(db, "nouvelle erreur", code="NET-TIMEOUT")

    errors = recent_errors(db)
    assert errors[0]["code"] == "NET-TIMEOUT"
    assert errors[-1]["code"] == ""  # erreur antérieure à la migration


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


def test_save_and_get_economic_agenda(tmp_path) -> None:
    from app.database import get_edition

    db = tmp_path / "test.db"
    init_db(db)
    agenda = [
        {
            "title": "Federal Funds Rate",
            "country": "USD",
            "datetime_iso": "2030-01-15T19:00:00+01:00",
            "impact": "High",
            "when": "2030-01-15T19:00:00+01:00",
            "day_offset": 0,
        }
    ]
    edition_id = save_edition(
        db, _digest(), "# Markdown", "ollama", "mistral", agenda=agenda
    )
    assert get_edition(db, edition_id)["economic_agenda"] == agenda

    replacement = save_edition(
        db, _digest("Nouvelle"), "# Markdown 2", "ollama", "mistral"
    )
    assert get_edition(db, replacement)["economic_agenda"] == []


def test_delete_old_editions(tmp_path) -> None:
    import sqlite3

    from app.database import delete_old_editions, get_edition, list_editions

    db = tmp_path / "test.db"
    init_db(db)
    old_id = save_edition(db, _digest("Ancienne"), "# md", "ollama", "mistral")

    connection = sqlite3.connect(db)
    connection.execute(
        "UPDATE editions SET edition_date = '2020-01-01' WHERE id = ?", (old_id,)
    )
    connection.commit()
    connection.close()

    # Une seconde édition du jour (date différente, donc pas de remplacement)
    new_id = save_edition(db, _digest("Récente"), "# md", "ollama", "mistral")
    assert new_id != old_id

    assert delete_old_editions(db, 0) == 0  # rétention désactivée
    assert delete_old_editions(db, 30) == 1

    assert list_editions(db)[0]["id"] == new_id
    assert get_edition(db, old_id) is None
    # seconde purge : rien à supprimer
    assert delete_old_editions(db, 30) == 0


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


def test_calendar_roundtrip_and_upcoming_filter(tmp_path) -> None:
    from app.database import get_calendar, save_calendar

    db = tmp_path / "test.db"
    init_db(db)
    events = [
        {
            "title": "Federal Funds Rate",
            "country": "USD",
            "datetime_iso": "2030-01-15T19:00:00+01:00",
            "time_label": "7:00pm",
            "impact": "High",
            "forecast": "4.25%",
            "previous": "4.00%",
            "url": "https://example.com/ffr",
        },
        {
            "title": "CPI allemand",
            "country": "EUR",
            "datetime_iso": "2020-01-10T09:00:00+01:00",
            "time_label": "11:00pm",
            "impact": "Medium",
            "forecast": "",
            "previous": "2.1%",
            "url": "",
        },
    ]
    assert save_calendar(db, events) == 2
    assert save_calendar(db, events) == 2  # remplacement, pas d'accumulation

    upcoming = get_calendar(db, after="2026-01-01T00:00:00+00:00")
    assert [event["title"] for event in upcoming] == ["Federal Funds Rate"]
    assert upcoming[0]["impact"] == "High"
    assert upcoming[0]["forecast"] == "4.25%"
    assert get_calendar(db)[0]["title"] == "CPI allemand"  # tri chronologique
    assert get_calendar(db, limit=1)[0]["title"] == "CPI allemand"

    save_calendar(db, [{}, {"title": ""}])
    assert get_calendar(db) == []


def test_calendar_survives_migration_of_existing_db(tmp_path) -> None:
    import sqlite3

    from app.database import get_tape, save_tape
    from app.feeds import FeedItem

    db = tmp_path / "test.db"
    init_db(db)
    connection = sqlite3.connect(db)
    connection.execute("ALTER TABLE news_tape RENAME TO news_tape_old")
    connection.execute(
        """CREATE TABLE news_tape (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               source TEXT NOT NULL,
               title TEXT NOT NULL,
               url TEXT NOT NULL UNIQUE,
               published_at TEXT NOT NULL DEFAULT ''
           )"""
    )
    connection.execute(
        "INSERT INTO news_tape (source, title, url) VALUES ('A', 'T', 'https://a.example/1')"
    )
    connection.execute("DROP TABLE news_tape_old")
    connection.commit()
    connection.close()

    init_db(db)
    save_tape(
        db,
        [
            FeedItem(
                source="A",
                title="La BCE décide",
                url="https://a.example/2",
                category="Éco",
            )
        ],
    )
    rows = get_tape(db)
    assert len(rows) == 2
    assert all(row["category"] == "Éco" for row in rows if row["url"].endswith("/2"))
