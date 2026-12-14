"""Tests de la codification courte des erreurs."""

import sqlite3
from unittest.mock import AsyncMock

import httpx
import pytest
from app.config import Config
from app.errors import describe_error, error_text
from app.llm import LLMAuthError, LLMError
from fastapi import HTTPException


def test_describe_error_http_status() -> None:
    request = httpx.Request("GET", "https://example.com")
    response = httpx.Response(503, request=request)
    error = httpx.HTTPStatusError(
        "service unavailable", request=request, response=response
    )
    assert describe_error(error) == "HTTP-503"


def test_describe_error_network() -> None:
    assert describe_error(httpx.ConnectError("refused")) == "NET-UNREACH"
    assert describe_error(httpx.ConnectTimeout("trop lent")) == "NET-UNREACH"
    assert describe_error(httpx.ReadTimeout("délai dépassé")) == "NET-TIMEOUT"
    assert describe_error(TimeoutError()) == "NET-TIMEOUT"
    assert describe_error(httpx.InvalidURL("://bad")) == "NET-ERR"


def test_describe_error_llm_and_database() -> None:
    assert describe_error(LLMAuthError("clé invalide")) == "LLM-AUTH"
    assert describe_error(LLMError("token repeat limit reached")) == "LLM-ERR"
    assert describe_error(sqlite3.OperationalError("no such table")) == "DB-ERR"
    assert describe_error(RuntimeError("aucune dépêche")) == "RUNTIME"
    assert describe_error(ValueError("json invalide")) == "VALUE"


def test_error_text_never_empty() -> None:
    assert error_text(httpx.ReadError("lecture interrompue")) == "lecture interrompue"
    assert error_text(httpx.ReadError("")).startswith("ReadError")
    assert "(sans message)" in error_text(httpx.ReadError("  "))
    assert (
        error_text(LLMError("token repeat limit reached"))
        == "token repeat limit reached"
    )


def test_describe_error_fallback_uses_class_name() -> None:
    class WeirdError(Exception):
        pass

    assert describe_error(WeirdError("??")) == "WEIRDERROR"


@pytest.mark.asyncio
async def test_generation_failure_records_error_code(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un échec de génération enregistre un code exploitable (ex. HTTP-502)."""
    from app import main
    from app.database import init_db, recent_errors

    init_db(tmp_path / "newsperso.db")
    monkeypatch.setattr(main, "config", Config(data_dir=tmp_path))
    request = httpx.Request("GET", "https://ollama.local/api/generate")
    response = httpx.Response(502, request=request)
    monkeypatch.setattr(
        "app.main.generate_edition",
        AsyncMock(
            side_effect=httpx.HTTPStatusError(
                "bad gateway", request=request, response=response
            )
        ),
    )

    with pytest.raises(HTTPException):
        await main._run_generation()

    errors = recent_errors(tmp_path / "newsperso.db")
    assert errors, "l'échec doit être journalisé"
    assert errors[0]["code"] == "HTTP-502"
    assert "bad gateway" in errors[0]["message"]
