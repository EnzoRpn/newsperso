"""Tests du rendu et du cycle complet de génération."""

from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from app.config import Config, _parse_feeds, load_config
from app.database import init_db
from app.feeds import FeedItem
from app.llm import Digest, DigestItem
from app.newsletter import format_french_date, generate_edition, render_markdown


def _digest() -> Digest:
    return Digest(
        headline="Journée dense sur la scène internationale.",
        essential=["Point un.", "Point deux.", "Point trois."],
        items=[
            DigestItem(
                topic="Économie",
                title="BCE : nouvelles tensions sur les taux",
                summary="La BCE a signalé des tensions sur les marchés.",
                source_name="Le Monde",
                source_url="https://example.com/bce",
            )
        ],
        explain_title="Qu'est-ce qu'un taux directeur ?",
        explain_body="Un taux directeur est le taux auquel une banque centrale prête aux banques.",
    )


def test_format_french_date() -> None:
    assert format_french_date(datetime(2025, 12, 9, 7, 0)) == "9 décembre 2025"


def test_render_markdown_contains_sections_and_source() -> None:
    markdown = render_markdown("9 décembre 2025", _digest())
    assert "# Newsletter Monde — 9 décembre 2025" in markdown
    assert "## L'essentiel" in markdown
    assert "## Économie" in markdown
    assert "[Le Monde](https://example.com/bce)" in markdown
    assert "## Pour comprendre : Qu'est-ce qu'un taux directeur ?" in markdown


def test_parse_feeds_config() -> None:
    feeds = _parse_feeds(
        "https://a.example/rss|Source A, https://b.example/rss|Source B"
    )
    assert feeds == (
        ("https://a.example/rss", "Source A"),
        ("https://b.example/rss", "Source B"),
    )
    assert _parse_feeds("nimporte-quoi") is None


def test_load_config_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "LLM_PROVIDER",
        "OLLAMA_URL",
        "OLLAMA_MODEL",
        "MISTRAL_API_KEY",
        "NEWSLETTER_HOUR",
        "MAX_ITEMS",
        "NEWS_FEEDS",
        "ENV_FILE",
        "DATA_DIR",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ENV_FILE", "/nonexistent/.env")
    config = load_config()
    assert config.provider == "ollama"
    assert config.ollama_model == "mistral"
    assert config.hour == 7
    assert config.max_items == 10
    assert len(config.feeds) == 10


def test_load_config_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV_FILE", "/nonexistent/.env")
    monkeypatch.setenv("LLM_PROVIDER", "mistral")
    monkeypatch.setenv("NEWSLETTER_HOUR", "19")
    monkeypatch.setenv("MAX_ITEMS", "42")
    monkeypatch.setenv("NEWS_FEEDS", "https://x.example/rss|X")
    config = load_config()
    assert config.provider == "mistral"
    assert config.hour == 19
    assert config.max_items == 20
    assert config.feeds == (("https://x.example/rss", "X"),)


async def test_generate_edition_end_to_end(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feed_items = [
        FeedItem(
            source="Le Monde",
            title="BCE : nouvelles tensions sur les taux",
            url="https://example.com/bce",
            summary="La BCE a signalé des tensions.",
            published="Tue, 09 Dec 2025 07:00:00 GMT",
        )
    ]
    summarize_mock = AsyncMock(return_value=_digest())
    monkeypatch.setattr(
        "app.newsletter.fetch_feeds", AsyncMock(return_value=feed_items)
    )
    monkeypatch.setattr("app.newsletter.summarize", summarize_mock)

    config = Config(data_dir=tmp_path)
    init_db(config.db_path)
    edition = await generate_edition(config)

    assert len(edition["items"]) == 1
    assert edition["headline"].startswith("Journée dense")
    assert edition["items"][0]["source_url"] == "https://example.com/bce"
    assert "Pour comprendre" in edition["markdown"]
    assert edition["provider"] == "ollama"
    summarize_mock.assert_awaited_once()


async def test_generate_edition_without_feeds_fails(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.newsletter.fetch_feeds", AsyncMock(return_value=[]))
    config = Config(data_dir=tmp_path)
    init_db(config.db_path)
    with pytest.raises(RuntimeError, match="aucune dépêche"):
        await generate_edition(config)
