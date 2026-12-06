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
