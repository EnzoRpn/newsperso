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
