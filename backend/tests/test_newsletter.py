"""Tests du rendu et du cycle complet de génération."""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import httpx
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
        "LLM_FALLBACK",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("ENV_FILE", "/nonexistent/.env")
    config = load_config()
    assert config.provider == "ollama"
    assert config.ollama_model == "mistral"
    assert config.hour == 7
    assert config.max_items == 10
    assert config.llm_fallback is True
    assert len(config.feeds) == 18


def test_load_config_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV_FILE", "/nonexistent/.env")
    monkeypatch.setenv("LLM_PROVIDER", "mistral")
    monkeypatch.setenv("NEWSLETTER_HOUR", "19")
    monkeypatch.setenv("MAX_ITEMS", "42")
    monkeypatch.setenv("NEWS_FEEDS", "https://x.example/rss|X")
    monkeypatch.setenv("LLM_FALLBACK", "false")
    config = load_config()
    assert config.provider == "mistral"
    assert config.hour == 19
    assert config.max_items == 20
    assert config.llm_fallback is False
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
    indicators_mock = AsyncMock(
        return_value=[
            {
                "symbol": "USD",
                "label": "Dollar US (EUR/USD)",
                "kind": "change",
                "value": 1.0801,
                "change_pct": 0.01,
                "source": "Banque centrale européenne (Frankfurter)",
            }
        ]
    )
    monkeypatch.setattr(
        "app.newsletter.fetch_feeds", AsyncMock(return_value=feed_items)
    )
    monkeypatch.setattr("app.newsletter.summarize", summarize_mock)
    monkeypatch.setattr("app.newsletter.fetch_indicators", indicators_mock)
    monkeypatch.setattr("app.newsletter.fetch_agenda", AsyncMock(return_value=[]))

    config = Config(data_dir=tmp_path)
    init_db(config.db_path)
    edition = await generate_edition(config)

    assert len(edition["items"]) == 1
    assert edition["headline"].startswith("Journée dense")
    assert edition["items"][0]["source_url"] == "https://example.com/bce"
    assert "Pour comprendre" in edition["markdown"]
    assert edition["provider"] == "ollama"
    assert edition["indicators"][0]["symbol"] == "USD"
    summarize_mock.assert_awaited_once()
    indicators_mock.assert_awaited_once()


async def test_generate_edition_includes_agenda(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    feed_items = [
        FeedItem(
            source="Le Monde",
            title="BCE : nouvelles tensions sur les taux",
            url="https://example.com/bce",
            summary="La BCE a signalé des tensions.",
        )
    ]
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
    monkeypatch.setattr(
        "app.newsletter.fetch_feeds", AsyncMock(return_value=feed_items)
    )
    monkeypatch.setattr("app.newsletter.summarize", AsyncMock(return_value=_digest()))
    monkeypatch.setattr("app.newsletter.fetch_indicators", AsyncMock(return_value=[]))
    agenda_mock = AsyncMock(return_value=agenda)
    monkeypatch.setattr("app.newsletter.fetch_agenda", agenda_mock)

    config = Config(data_dir=tmp_path)
    init_db(config.db_path)
    edition = await generate_edition(config)

    agenda_mock.assert_awaited_once_with(config.timezone)
    assert edition["economic_agenda"][0]["title"] == "Federal Funds Rate"


async def test_generate_edition_without_feeds_fails(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.newsletter.fetch_feeds", AsyncMock(return_value=[]))
    config = Config(data_dir=tmp_path)
    init_db(config.db_path)
    with pytest.raises(RuntimeError, match="aucune dépêche"):
        await generate_edition(config)


def test_normalize_topic() -> None:
    from app.newsletter import normalize_topic

    assert normalize_topic("Économie") == "Économie"
    assert normalize_topic("économie mondiale") == "Économie"
    assert normalize_topic("Economie") == "Économie"
    assert normalize_topic("Géopolitique") == "Géopolitique & diplomatie"
    assert normalize_topic("conflits armés") == "Conflits & sécurité"
    assert normalize_topic("climat et énergie") == "Science, tech & climat"
    assert normalize_topic("Sport") == "Sport"
    assert normalize_topic("météo inconnue") == "Autre"
    assert normalize_topic("") == "Autre"
    assert normalize_topic(None) == "Autre"


def test_sanitize_sources_keeps_known_url() -> None:
    from app.newsletter import sanitize_sources

    feed_items = [
        FeedItem(
            source="Le Monde", title="BCE : tensions", url="https://example.com/bce"
        )
    ]
    digest = _digest()
    sanitize_sources(digest, feed_items)
    assert digest.items[0].source_url == "https://example.com/bce"
    assert digest.items[0].source_name == "Le Monde"


def test_sanitize_sources_repairs_similar_title() -> None:
    from app.newsletter import sanitize_sources

    feed_items = [
        FeedItem(
            source="Le Monde",
            title="BCE : nouvelles tensions sur les taux directeurs",
            url="https://lemonde.example/bce-tensions",
        )
    ]
    digest = _digest()
    digest.items[0].source_url = "https://site-invente.example/article-faux"
    digest.items[0].source_name = "Le Monde"
    sanitize_sources(digest, feed_items)
    assert digest.items[0].source_url == "https://lemonde.example/bce-tensions"
    assert digest.items[0].source_name == "Le Monde"


def test_sanitize_sources_drops_unknown() -> None:
    from app.newsletter import sanitize_sources

    feed_items = [
        FeedItem(
            source="BBC News", title="Sommet européen", url="https://bbc.example/summit"
        )
    ]
    digest = _digest()
    digest.items[0].source_url = "https://invente.example/lien-fantome"
    digest.items[0].source_name = "Journal Mystère"
    sanitize_sources(digest, feed_items)
    assert digest.items[0].source_url == ""
    assert digest.items[0].source_name == ""


def test_post_process_normalizes_topics() -> None:
    from app.newsletter import post_process

    feed_items = [
        FeedItem(
            source="Le Monde", title="BCE : tensions", url="https://example.com/bce"
        )
    ]
    digest = _digest()
    digest.items[0].topic = "économie et monnaie"
    post_process(digest, feed_items)
    assert digest.items[0].topic == "Économie"


async def test_generate_edition_dedupes_with_history(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.database import init_db

    feed_items = [
        FeedItem(
            source="Le Monde",
            title="BCE : nouvelles tensions sur les taux",
            url="https://example.com/bce",
        )
    ]
    summarize_mock = AsyncMock(return_value=_digest())
    monkeypatch.setattr(
        "app.newsletter.fetch_feeds", AsyncMock(return_value=feed_items)
    )
    monkeypatch.setattr("app.newsletter.summarize", summarize_mock)
    monkeypatch.setattr("app.newsletter.fetch_indicators", AsyncMock(return_value=[]))
    monkeypatch.setattr("app.newsletter.fetch_agenda", AsyncMock(return_value=[]))

    config = Config(data_dir=tmp_path)
    init_db(config.db_path)
    await generate_edition(config)

    kwargs = summarize_mock.await_args.kwargs
    assert kwargs["recent_headlines"] == []

    # Seconde génération le même jour : l'historique exclut l'édition du jour
    summarize_mock.reset_mock()
    await generate_edition(config)
    assert summarize_mock.await_args.kwargs["recent_headlines"] == []


def test_load_config_topics_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV_FILE", "/nonexistent/.env")
    monkeypatch.setenv("NEWS_TOPICS", "Économie, Sport, Culture & médias")
    config = load_config()
    assert config.topics == ("Économie", "Sport", "Culture & médias")


def test_normalize_topic_with_custom_topics() -> None:
    from app.newsletter import normalize_topic

    topics = ("Économie", "Sport")
    assert normalize_topic("Économie", topics) == "Économie"
    assert normalize_topic("football", topics) == "Sport"
    assert normalize_topic("santé", topics) == "Autre"


def test_clean_excerpt_strips_html() -> None:
    from app.newsletter import _clean_excerpt

    raw = "<p>La BCE a  relevé ses taux.</p><b>Détails à suivre.</b>"
    assert _clean_excerpt(raw) == "La BCE a relevé ses taux. Détails à suivre."


def test_clean_excerpt_truncates_long_text() -> None:
    from app.newsletter import _clean_excerpt

    text = "mot " * 500
    cleaned = _clean_excerpt(text)
    assert cleaned.endswith(" …")
    assert len(cleaned) < 900


def test_normalize_region() -> None:
    from app.newsletter import normalize_region

    assert normalize_region("France") == "France"
    assert normalize_region("asie") == "Asie"
    assert normalize_region("afrique") == "Afrique"
    assert normalize_region("Australie") == "Océanie"
    assert normalize_region("Nouvelle-Zélande") == "Océanie"
    assert normalize_region("États-Unis") == "Amériques"
    assert normalize_region("union européenne") == "Europe"
    assert normalize_region("moyen-orient") == "Monde"
    assert normalize_region("planète Mars") == "Monde"
    assert normalize_region("") == "Monde"
    assert normalize_region(None) == "Monde"


def test_post_process_normalizes_region() -> None:
    from app.newsletter import post_process

    feed_items = [
        FeedItem(
            source="Le Monde", title="BCE : tensions", url="https://example.com/bce"
        )
    ]
    digest = _digest()
    digest.items[0].region = "Europe de l'Est"
    post_process(digest, feed_items)
    assert digest.items[0].region == "Europe"


async def test_generate_edition_falls_back_without_llm(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.llm import LLMError

    feed_items = [
        FeedItem(
            source="Le Monde",
            title="La BCE relève ses taux directeurs",
            url="https://example.com/bce",
            summary=(
                "La BCE a relevé ses taux de 25 points de base. La lutte contre "
                "l'inflation se poursuit, et les marchés attendent la suite."
            ),
        ),
        FeedItem(
            source="BBC News",
            title="Cessez-le-feu : les pourparlers reprennent à Genève",
            url="https://example.com/ceasefire",
            summary="Les négociateurs se retrouvent à Genève. La guerre a déplacé des millions de personnes.",
        ),
        FeedItem(
            source="The Guardian",
            title="Une journée calme dans le port de Sydney",
            url="https://example.com/sydney",
            summary="",
        ),
    ]
    monkeypatch.setattr(
        "app.newsletter.fetch_feeds", AsyncMock(return_value=feed_items)
    )
    monkeypatch.setattr(
        "app.newsletter.summarize",
        AsyncMock(side_effect=LLMError("token repeat limit reached")),
    )
    monkeypatch.setattr("app.newsletter.fetch_indicators", AsyncMock(return_value=[]))
    monkeypatch.setattr("app.newsletter.fetch_agenda", AsyncMock(return_value=[]))

    config = Config(data_dir=tmp_path)
    init_db(config.db_path)
    edition = await generate_edition(config)

    assert edition["provider"] == "local"
    assert "sans IA" in edition["model"]
    assert len(edition["items"]) == 3
    assert edition["items"][0]["source_url"] == "https://example.com/bce"
    assert edition["items"][0]["title"] == "La BCE relève ses taux directeurs"
    assert edition["items"][1]["topic"] == "Conflits & sécurité"
    assert {item["source_url"] for item in edition["items"]} <= {
        feed.url for feed in feed_items
    }
    assert "Pour comprendre" in edition["markdown"]
    assert "sans IA" in edition["markdown"]


async def test_generate_edition_raises_when_fallback_disabled(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.llm import LLMError

    feed_items = [
        FeedItem(
            source="A", title="Titre", url="https://example.com/1", summary="Résumé."
        )
    ]
    monkeypatch.setattr(
        "app.newsletter.fetch_feeds", AsyncMock(return_value=feed_items)
    )
    monkeypatch.setattr(
        "app.newsletter.summarize", AsyncMock(side_effect=LLMError("boom"))
    )
    monkeypatch.setattr("app.newsletter.fetch_agenda", AsyncMock(return_value=[]))
    config = Config(data_dir=tmp_path, llm_fallback=False)
    init_db(config.db_path)
    with pytest.raises(LLMError):
        await generate_edition(config)


def _event(title, when, impact, country="USD"):
    return {
        "title": title,
        "country": country,
        "datetime_iso": when.isoformat() if when else "",
        "time_label": "",
        "impact": impact,
        "forecast": "",
        "previous": "",
        "url": "",
    }


async def test_fetch_agenda_filters_and_sorts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.newsletter import fetch_agenda

    zone = ZoneInfo("Europe/Paris")
    now = datetime.now(zone)
    # Offsets calculés relativement à l'heure d'exécution (le test peut
    # tourner près de minuit : now+3h tombe alors « demain »). Pour l'échéance
    # de demain, on fige midi : aucune heure d'exécution ne la repousse à J+2.
    cpi_when = now + timedelta(hours=3)
    rba_when = (now + timedelta(days=1)).replace(
        hour=12, minute=0, second=0, microsecond=0
    )
    events = [
        _event("CPI US", cpi_when, "High"),
        _event("Cash Rate RBA", rba_when, "Medium", "AUD"),
        _event("Low impact", now + timedelta(hours=1), "Low"),
        _event("Trop loin", now + timedelta(days=3), "High"),
        _event("Sans date", None, "High"),
    ]
    monkeypatch.setattr("app.newsletter.fetch_calendar", AsyncMock(return_value=events))

    agenda = await fetch_agenda("Europe/Paris")

    assert [row["title"] for row in agenda] == ["CPI US", "Cash Rate RBA"]
    assert agenda[0]["day_offset"] == (cpi_when.date() - now.date()).days
    assert agenda[1]["day_offset"] == (rba_when.date() - now.date()).days
    assert datetime.fromisoformat(agenda[0]["when"]).tzinfo is not None


async def test_fetch_agenda_caps_at_eight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.newsletter import AGENDA_MAX_EVENTS, fetch_agenda

    zone = ZoneInfo("Europe/Paris")
    now = datetime.now(zone)
    events = [
        _event(f"Événement {index}", now + timedelta(minutes=30 + index), "High")
        for index in range(12)
    ]
    monkeypatch.setattr("app.newsletter.fetch_calendar", AsyncMock(return_value=events))

    agenda = await fetch_agenda("Europe/Paris")

    assert len(agenda) == AGENDA_MAX_EVENTS == 8


async def test_fetch_agenda_resilient_to_calendar_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.newsletter import fetch_agenda

    monkeypatch.setattr(
        "app.newsletter.fetch_calendar",
        AsyncMock(side_effect=httpx.ConnectError("réseau coupé")),
    )

    assert await fetch_agenda("Europe/Paris") == []


def test_fallback_digest_prioritizes_corroborated_items() -> None:
    from app.newsletter import _fallback_digest

    feed_items = [
        FeedItem(
            source="Le Monde",
            title="La BCE relève ses taux directeurs",
            url="https://a.example/1",
            summary="La BCE a relevé ses taux.",
        ),
        FeedItem(
            source="The Guardian",
            title="La BCE relève ses taux directeurs face à l'inflation",
            url="https://b.example/2",
            summary="The ECB raised rates.",
        ),
        FeedItem(
            source="Le Figaro",
            title="Un festival de musique attire la foule",
            url="https://c.example/3",
            summary="Le festival a attiré la foule.",
        ),
    ]
    digest = _fallback_digest(feed_items, max_items=2, headlines=[], date_label="")

    selected = [item.source_url for item in digest.items]
    assert "https://a.example/1" in selected
    assert "https://b.example/2" in selected
    assert "https://c.example/3" not in selected


def test_fallback_digest_skips_recent_headlines(tmp_path) -> None:
    from app.newsletter import _fallback_digest

    items = [
        FeedItem(
            source="A",
            title="BCE : tensions sur les taux",
            url="https://example.com/bce",
            summary="La BCE signale des tensions.",
        )
    ]
    with pytest.raises(RuntimeError):
        _fallback_digest(items, 10, ["BCE : tensions sur les taux"], "9 décembre 2025")
    digest = _fallback_digest(items, 10, [], "9 décembre 2025")
    assert len(digest.items) == 1
    assert "9 décembre 2025" in digest.headline
    assert digest.essential == ["BCE : tensions sur les taux"]
    assert "invent" in digest.explain_body


def test_fallback_digest_caps_per_region() -> None:
    from app.newsletter import _fallback_digest

    items = [
        FeedItem(
            source="A",
            title=f"Le Japon annonce une mesure économique numéro {index}",
            url=f"https://example.com/{index}",
            summary=f"Détail de la mesure {index}.",
        )
        for index in range(6)
    ]
    digest = _fallback_digest(items, 10, [], "9 décembre 2025")
    assert len(digest.items) <= 4  # plafond par zone (max_items / 3, au moins 2)
    assert all(item.region == "Asie" for item in digest.items)
