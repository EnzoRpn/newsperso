"""Tests des notifications ntfy et des alertes calendrier."""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import httpx
import pytest
from app.config import Config
from app.notifications import send_ntfy


def _client(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_send_ntfy_success() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content.decode()
        seen["headers"] = dict(request.headers)
        return httpx.Response(200, text="OK")

    async with _client(handler) as client:
        sent = await send_ntfy(
            client,
            "https://ntfy.sh/mon-topic",
            "Échec de génération",
            title="newsperso",
            priority="high",
            tags="warning",
            token="tk_secret",
        )

    assert sent is True
    assert seen["url"] == "https://ntfy.sh/mon-topic"
    assert seen["body"] == "Échec de génération"
    assert seen["headers"]["title"] == "newsperso"
    assert seen["headers"]["priority"] == "high"
    assert seen["headers"]["tags"] == "warning"
    assert seen["headers"]["authorization"] == "Bearer tk_secret"


async def test_send_ntfy_server_error_returns_false() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async with _client(handler) as client:
        assert await send_ntfy(client, "https://ntfy.sh/mon-topic", "message") is False


async def test_send_ntfy_without_url_is_noop() -> None:
    async with _client(lambda request: httpx.Response(200)) as client:
        assert await send_ntfy(client, "", "message") is False


@pytest.mark.asyncio
async def test_calendar_alert_notifies_imminent_high_event(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import main

    zone = ZoneInfo("Europe/Paris")
    now = datetime.now(zone)
    events = [
        {
            "title": "Federal Funds Rate",
            "country": "USD",
            "impact": "High",
            "datetime_iso": (now + timedelta(minutes=20)).isoformat(),
        },
        {
            "title": "Trop tôt",
            "country": "EUR",
            "impact": "High",
            "datetime_iso": (now + timedelta(hours=3)).isoformat(),
        },
        {
            "title": "Faible",
            "country": "EUR",
            "impact": "Low",
            "datetime_iso": (now + timedelta(minutes=10)).isoformat(),
        },
        {
            "title": "Passé",
            "country": "EUR",
            "impact": "High",
            "datetime_iso": (now - timedelta(hours=1)).isoformat(),
        },
    ]
    monkeypatch.setattr(
        main, "config", Config(data_dir=tmp_path, ntfy_url="https://ntfy.sh/mon-topic")
    )
    monkeypatch.setattr(main, "get_calendar", lambda *a, **k: events)
    notify_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(main, "_notify", notify_mock)
    main._sent_alerts.clear()

    await main._check_calendar_alerts()

    notify_mock.assert_awaited_once()
    assert "Federal Funds Rate" in notify_mock.await_args.args[1]


@pytest.mark.asyncio
async def test_calendar_alert_deduplicates(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import main

    zone = ZoneInfo("Europe/Paris")
    now = datetime.now(zone)
    events = [
        {
            "title": "CPI US",
            "country": "USD",
            "impact": "High",
            "datetime_iso": (now + timedelta(minutes=15)).isoformat(),
        },
    ]
    monkeypatch.setattr(
        main, "config", Config(data_dir=tmp_path, ntfy_url="https://ntfy.sh/mon-topic")
    )
    monkeypatch.setattr(main, "get_calendar", lambda *a, **k: events)
    notify_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(main, "_notify", notify_mock)
    main._sent_alerts.clear()

    await main._check_calendar_alerts()
    await main._check_calendar_alerts()

    notify_mock.assert_awaited_once()
    main._sent_alerts.clear()


@pytest.mark.asyncio
async def test_calendar_alert_disabled_without_ntfy_url(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import main

    monkeypatch.setattr(main, "config", Config(data_dir=tmp_path))
    notify_mock = AsyncMock(return_value=True)
    monkeypatch.setattr(main, "_notify", notify_mock)

    await main._check_calendar_alerts()

    notify_mock.assert_not_awaited()
