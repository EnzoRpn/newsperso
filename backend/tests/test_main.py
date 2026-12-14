"""Tests du comportement au démarrage et des endpoints."""

from unittest.mock import AsyncMock

import pytest
from app.config import Config
from app.main import _maybe_generate_on_startup
from fastapi import HTTPException


async def test_startup_generation_retries_then_abandons(tmp_path, monkeypatch) -> None:
    from app.database import init_db

    init_db(tmp_path / "newsperso.db")
    attempts = {"count": 0}

    async def failing_generation() -> dict:
        attempts["count"] += 1
        raise HTTPException(status_code=502, detail="LLM injoignable")

    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, generate_on_startup=True)
    )
    monkeypatch.setattr("app.main._run_generation", failing_generation)
    monkeypatch.setattr("app.main.asyncio.sleep", fake_sleep)

    await _maybe_generate_on_startup()

    assert attempts["count"] == 3
    assert sleeps == [30.0, 30.0]


async def test_startup_generation_skipped_when_disabled(tmp_path, monkeypatch) -> None:
    async def unexpected() -> dict:
        raise AssertionError("ne doit pas être appelé")

    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, generate_on_startup=False)
    )
    monkeypatch.setattr("app.main._run_generation", unexpected)

    await _maybe_generate_on_startup()


async def test_startup_generation_success_first_try(tmp_path, monkeypatch) -> None:
    attempts = {"count": 0}

    async def succeeding_generation() -> dict:
        attempts["count"] += 1
        return {"id": 1}

    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, generate_on_startup=True)
    )
    monkeypatch.setattr("app.main._run_generation", succeeding_generation)
    monkeypatch.setattr("app.main.latest_edition_date", lambda _path: None)

    await _maybe_generate_on_startup()

    assert attempts["count"] == 1


async def test_failed_generation_is_recorded(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.database import init_db, recent_errors

    init_db(tmp_path / "newsperso.db")
    monkeypatch.setattr("app.main.config", Config(data_dir=tmp_path))
    monkeypatch.setattr(
        "app.main.generate_edition",
        AsyncMock(side_effect=RuntimeError("Ollama a explos")),
    )

    with pytest.raises(HTTPException):
        await main_module._run_generation()

    errors = recent_errors(tmp_path / "newsperso.db")
    assert len(errors) == 1
    assert "Ollama a explos" in errors[0]["message"]


async def test_item_article_endpoint(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.database import get_edition, init_db, save_edition
    from app.llm import Digest, DigestItem

    db = tmp_path / "newsperso.db"
    init_db(db)
    digest = Digest(
        headline="Test.",
        essential=["Un."],
        items=[
            DigestItem(
                topic="Économie",
                title="BCE : tensions",
                summary="Résumé.",
                source_name="Le Monde",
                source_url="https://example.com/bce",
            )
        ],
        explain_title="Qu'est-ce qu'un taux ?",
        explain_body="Explication.",
    )
    edition_id = save_edition(db, digest, "# M", "ollama", "mistral")
    item_id = get_edition(db, edition_id)["items"][0]["id"]

    calls = {"count": 0}

    async def fake_develop_article(*args, **kwargs):
        calls["count"] += 1
        return "Article détaillé."

    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, tape_on_startup=False)
    )
    monkeypatch.setattr("app.main.develop_article", fake_develop_article)

    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as client:
        first = client.post(f"/api/items/{item_id}/article")
        assert first.status_code == 200
        assert first.json()["article"] == "Article détaillé."
        second = client.post(f"/api/items/{item_id}/article")
        assert second.status_code == 200
        assert second.json()["article"] == "Article détaillé."
    assert calls["count"] == 1

    missing = client.post("/api/items/9999/article")
    assert missing.status_code == 404


async def test_tape_and_indicators_endpoints(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.database import init_db, save_tape
    from app.feeds import FeedItem

    db = tmp_path / "newsperso.db"
    init_db(db)
    save_tape(
        db,
        [
            FeedItem(
                source="MarketWatch",
                title="Fed : décision attendue",
                url="https://mw.example/1",
                category="Éco",
            )
        ],
    )

    async def fake_indicators(client):
        return [
            {
                "symbol": "USD",
                "label": "Dollar US (EUR/USD)",
                "kind": "change",
                "value": 1.0801,
                "change_pct": -0.24,
                "source": "BCE",
                "history": [1.09, 1.085, 1.0801],
            }
        ]

    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, tape_on_startup=False)
    )
    monkeypatch.setattr("app.main.fetch_indicators", fake_indicators)

    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as client:
        tape = client.get("/api/tape").json()
        assert len(tape) == 1
        assert tape[0]["source"] == "MarketWatch"
        assert tape[0]["title"] == "Fed : décision attendue"

        indicators = client.get("/api/indicators").json()
        assert indicators[0]["symbol"] == "USD"
        assert indicators[0]["history"] == [1.09, 1.085, 1.0801]

        tape_row = client.get("/api/tape").json()[0]
        assert tape_row["category"] == "Éco"


def test_calendar_endpoint_filters_upcoming(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.database import init_db, save_calendar

    db = tmp_path / "newsperso.db"
    init_db(db)
    save_calendar(
        db,
        [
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
                "time_label": "",
                "impact": "Medium",
                "forecast": "",
                "previous": "2.1%",
                "url": "",
            },
        ],
    )
    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, tape_on_startup=False)
    )

    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as client:
        events = client.get("/api/calendar").json()
    assert [event["title"] for event in events] == ["Federal Funds Rate"]
    assert events[0]["country"] == "USD"
    assert events[0]["datetime_iso"] == "2030-01-15T19:00:00+01:00"


async def test_feed_xml_lists_editions(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.config import Config
    from app.database import init_db, save_edition
    from app.llm import Digest, DigestItem

    db = tmp_path / "newsperso.db"
    init_db(db)
    digest = Digest(
        headline="Journée dense & riche.",
        essential=["Un."],
        items=[
            DigestItem(
                topic="Économie",
                title="BCE : tensions",
                summary="La BCE a signalé des tensions.",
                source_name="Le Monde",
                source_url="https://example.com/bce",
            )
        ],
        explain_title="Pourquoi ?",
        explain_body="Explication.",
    )
    save_edition(db, digest, "# M", "ollama", "mistral")
    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, tape_on_startup=False)
    )

    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as client:
        response = client.get("/feed.xml")
        assert response.status_code == 200
        assert "rss" in response.headers["content-type"]
        body = response.text
        assert '<rss version="2.0">' in body
        assert "Newsletter Monde —" in body
        assert "Journée dense &amp; riche." in body  # échappé pour le XML


async def test_password_gate_and_login(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.config import Config
    from app.database import init_db, list_editions

    db = tmp_path / "newsperso.db"
    init_db(db)
    monkeypatch.setattr(
        "app.main.config",
        Config(data_dir=tmp_path, tape_on_startup=False, password="s3cret"),
    )

    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as client:
        # sans session : les données sont verrouillées, la page racine redirige
        assert client.get("/api/editions").status_code == 401
        assert client.get("/feed.xml").status_code == 401
        page = client.get("/", follow_redirects=False)
        assert page.status_code == 303
        assert page.headers["location"] == "/login"

        # mauvais mot de passe : 401 avec la page de connexion
        refused = client.post("/login", data={"password": "wrong"})
        assert refused.status_code == 401
        assert "incorrect" in refused.text

        # bon mot de passe : cookie de session posé, accès complet
        accepted = client.post(
            "/login", data={"password": "s3cret"}, follow_redirects=False
        )
        assert accepted.status_code == 303
        authed = client.get("/api/editions")
        assert authed.status_code == 200
        assert authed.json() == list_editions(db)

        # les assets sans donnée restent accessibles sans session
        fresh = TestClient(main_module.app)
        with fresh:
            assert fresh.get("/app.js").status_code == 200
            assert fresh.get("/style.css").status_code == 200
            assert fresh.get("/login").status_code == 200


async def test_no_password_means_open_access(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.config import Config
    from app.database import init_db

    db = tmp_path / "newsperso.db"
    init_db(db)
    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, tape_on_startup=False)
    )

    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as client:
        assert client.get("/api/editions").status_code == 200
        assert client.get("/").status_code == 200


async def test_tts_endpoint_states(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.config import Config
    from app.database import init_db, list_editions, save_edition
    from app.llm import Digest, DigestItem

    db = tmp_path / "newsperso.db"
    init_db(db)
    monkeypatch.setattr(
        "app.main.config", Config(data_dir=tmp_path, tape_on_startup=False)
    )
    digest = Digest(
        headline="Titre du briefing",
        essential=["Point un."],
        items=[
            DigestItem(
                topic="Économie",
                title="Info",
                summary="Résumé.",
                source_name="Le Monde",
                source_url="https://example.com/a",
            )
        ],
        explain_title="t",
        explain_body="b",
    )
    save_edition(db, digest, "# M", "ollama", "mistral")
    editions = list_editions(db)
    edition_id = editions[0]["id"]

    from fastapi.testclient import TestClient

    with TestClient(main_module.app) as client:
        # Piper non configuré : 503 explicite
        absent = client.get(f"/api/editions/{edition_id}/tts")
        assert absent.status_code == 503
        assert "PIPER_VOICE" in absent.json()["detail"]

        # édition inconnue avec Piper configuré : 404
        monkeypatch.setattr(
            "app.main.config",
            Config(data_dir=tmp_path, tape_on_startup=False, piper_voice="/v.onnx"),
        )
        missing = client.get("/api/editions/999999/tts")
        assert missing.status_code == 404

        # Piper configuré : WAV renvoyé
        def fake_synthesize(edition, voice, data_dir):
            assert voice == "/v.onnx"
            return b"RIFFfake-wav"

        monkeypatch.setattr("app.main.synthesize_briefing", fake_synthesize)
        ok = client.get(f"/api/editions/{edition_id}/tts")
        assert ok.status_code == 200
        assert ok.headers["content-type"].startswith("audio/wav")
        assert ok.content == b"RIFFfake-wav"

        # Piper en panne : 503 (indisponible) avec message
        from app.tts import TTSUnavailable

        def fake_unavailable(edition, voice, data_dir):
            raise TTSUnavailable("Piper n'est pas installé")

        monkeypatch.setattr("app.main.synthesize_briefing", fake_unavailable)
        down = client.get(f"/api/editions/{edition_id}/tts")
        assert down.status_code == 503
        assert "installé" in down.json()["detail"]


def test_status_reports_version_and_tts(tmp_path, monkeypatch) -> None:
    import app.main as main_module
    from app.config import Config
    from fastapi.testclient import TestClient

    monkeypatch.setattr(
        "app.main.config",
        Config(
            data_dir=tmp_path,
            tape_on_startup=False,
            piper_voice="/data/piper/fr_FR-siwis-medium.onnx",
        ),
    )

    with TestClient(main_module.app) as client:
        payload = client.get("/api/status").json()
    assert payload["version"] == main_module.APP_VERSION
    assert payload["tts"]["configured"] is True
    assert payload["tts"]["voice"] == "fr_FR-siwis-medium.onnx"
