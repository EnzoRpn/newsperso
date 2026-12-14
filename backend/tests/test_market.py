"""Tests de la collecte des indicateurs économiques (Frankfurter + Stooq/Yahoo)."""

import httpx
import pytest
from app.market import Indicator, _change_pct, _parse_stooq_closes, fetch_indicators

FRANKFURTER_BODY = {
    "amount": 1.0,
    "base": "EUR",
    "rates": {
        "2026-12-01": {"USD": 1.08, "GBP": 0.83},
        "2026-12-04": {"USD": 1.0801, "GBP": 0.83413},
    },
}

STOOQ_BODY = (
    "Date,Open,High,Low,Close,Volume\n"
    "2026-12-03,7500,7560,7480,7543.21,\n"
    "2026-12-04,7543,7600,7530,7600.50,\n"
)

YAHOO_BODY = {
    "chart": {
        "result": [
            {
                "indicators": {
                    "quote": [
                        {"close": [7543.21, None, 7600.5]},
                    ]
                }
            }
        ]
    }
}


def _handler_factory(
    frankfurter_status=200,
    stooq_status=200,
    stooq_body=STOOQ_BODY,
    yahoo_status=200,
    yahoo_body=YAHOO_BODY,
):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.frankfurter.dev":
            if frankfurter_status != 200:
                return httpx.Response(frankfurter_status)
            return httpx.Response(200, json=FRANKFURTER_BODY)
        if request.url.host == "stooq.com":
            if stooq_status != 200:
                return httpx.Response(stooq_status)
            return httpx.Response(200, text=stooq_body)
        if yahoo_status != 200:
            return httpx.Response(yahoo_status)
        return httpx.Response(200, json=yahoo_body)

    return handler


async def _fetch(handler) -> list[dict]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await fetch_indicators(client)


async def test_fetch_indicators_combines_fx_and_quotes() -> None:
    indicators = await _fetch(_handler_factory())
    by_symbol = {entry["symbol"]: entry for entry in indicators}
    assert by_symbol["USD"]["value"] == 1.0801
    assert by_symbol["USD"]["kind"] == "change"
    assert by_symbol["USD"]["change_pct"] == round((1.0801 / 1.08 - 1) * 100, 2)
    assert by_symbol["^cac"]["value"] == 7600.5
    assert by_symbol["^cac"]["kind"] == "indice"
    assert by_symbol["^cac"]["source"] == "Stooq"
    assert by_symbol["^cac"]["change_pct"] == round((7600.5 / 7543.21 - 1) * 100, 2)
    assert by_symbol["xauusd"]["kind"] == "matière première"
    assert len(indicators) == 10


async def test_stooq_failure_falls_back_to_yahoo() -> None:
    indicators = await _fetch(_handler_factory(stooq_status=500))
    by_symbol = {entry["symbol"]: entry for entry in indicators}
    assert by_symbol["USD"]["source"] == "Banque centrale européenne (Frankfurter)"
    assert by_symbol["^FCHI"]["source"] == "Yahoo Finance"
    assert by_symbol["^FCHI"]["label"] == "CAC 40"
    assert by_symbol["^FCHI"]["value"] == 7600.5
    assert len(indicators) == 10


async def test_stooq_empty_history_falls_back_to_yahoo() -> None:
    empty = "Date,Open,High,Low,Close,Volume\n"
    indicators = await _fetch(_handler_factory(stooq_body=empty))
    by_symbol = {entry["symbol"]: entry for entry in indicators}
    assert by_symbol["^FCHI"]["source"] == "Yahoo Finance"
    assert "USD" in by_symbol


async def test_all_quote_sources_fail_keeps_fx_only() -> None:
    indicators = await _fetch(_handler_factory(stooq_status=500, yahoo_status=500))
    symbols = {entry["symbol"] for entry in indicators}
    assert symbols == {"USD", "GBP"}


async def test_fetch_indicators_returns_empty_when_all_fail() -> None:
    indicators = await _fetch(
        _handler_factory(frankfurter_status=500, stooq_status=500, yahoo_status=500)
    )
    assert indicators == []


async def test_yahoo_insufficient_history_is_skipped() -> None:
    empty_yahoo = {"chart": {"result": [{"indicators": {"quote": [{"close": []}]}}]}}
    indicators = await _fetch(
        _handler_factory(stooq_status=500, yahoo_body=empty_yahoo)
    )
    symbols = {entry["symbol"] for entry in indicators}
    assert "USD" in symbols
    assert symbols.isdisjoint({"^cac", "^FCHI", "xauusd"})


def test_parse_stooq_closes_strips_thousands_separators() -> None:
    body = 'Date,Close\n2026-12-03,"7,543.21"\n2026-12-04,"7,600.50"\n'
    assert _parse_stooq_closes(body) == [7543.21, 7600.5]


def test_parse_stooq_closes_skips_invalid_rows() -> None:
    body = "Date,Close\n2026-12-03,abc\n2026-12-04,100.5\n"
    assert _parse_stooq_closes(body) == [100.5]


def test_change_pct_requires_two_closes() -> None:
    assert _change_pct([]) is None
    assert _change_pct([100.0]) is None
    assert _change_pct([100.0, 110.0]) == 10.0
    assert _change_pct([110.0, 99.0]) == -10.0


def test_indicator_as_dict() -> None:
    indicator = Indicator("^cac", "CAC 40", "indice", 7600.5, 0.76, "Stooq")
    payload = indicator.as_dict()
    assert payload["symbol"] == "^cac"
    assert payload["change_pct"] == 0.76
    assert set(payload) == {
        "symbol",
        "label",
        "kind",
        "value",
        "change_pct",
        "source",
        "history",
        "history_dates",
    }
    assert payload["history"] == []
    assert payload["history_dates"] == []


def test_stooq_indicator_includes_history() -> None:
    body = "Date,Close\n" + "".join(
        f"2026-12-0{day},1{day}00.0\n" for day in range(1, 9)
    )
    closes = _parse_stooq_closes(body)
    assert len(closes) == 8
    assert closes[-1] == 1800.0


@pytest.mark.parametrize(
    ("closes", "expected"),
    [
        ([100.0, 50.0], -50.0),
        ([2.0, 1.0, 4.0], 300.0),
    ],
)
def test_change_pct_uses_last_two_values(closes: list[float], expected: float) -> None:
    assert _change_pct(closes) == expected


YAHOO_BODY_TIMESTAMPS = {
    "chart": {
        "result": [
            {
                "timestamp": [1764739200, 1764825600, 1764912000],
                "indicators": {"quote": [{"close": [7543.21, None, 7600.5]}]},
            }
        ]
    }
}


async def test_indicators_include_history_dates() -> None:
    indicators = await _fetch(_handler_factory())
    by_symbol = {entry["symbol"]: entry for entry in indicators}
    assert by_symbol["USD"]["history_dates"] == ["2026-12-01", "2026-12-04"]
    assert by_symbol["USD"]["history"] == [1.08, 1.0801]
    assert by_symbol["^cac"]["history_dates"] == ["2026-12-03", "2026-12-04"]
    assert by_symbol["^cac"]["history"] == [7543.21, 7600.5]


async def test_yahoo_history_dates_from_timestamps() -> None:
    async def run() -> list[dict]:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                _handler_factory(stooq_status=500, yahoo_body=YAHOO_BODY_TIMESTAMPS)
            )
        ) as client:
            return await fetch_indicators(client)

    indicators = await run()
    by_symbol = {entry["symbol"]: entry for entry in indicators}
    dates = by_symbol["^FCHI"]["history_dates"]
    assert len(dates) == 2
    assert dates[0].startswith("2025-12-") or dates[0].startswith("2025-12")


async def test_yahoo_requests_one_month_of_history() -> None:
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "query1.finance.yahoo.com":
            captured["range"] = request.url.params.get("range")
            return httpx.Response(200, json=YAHOO_BODY_TIMESTAMPS)
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await fetch_indicators(client)
    assert captured.get("range") == "1mo"


def test_indicator_payload_includes_history_dates() -> None:
    indicator = Indicator(
        "^cac",
        "CAC 40",
        "indice",
        7600.5,
        0.76,
        "Stooq",
        [7543.21, 7600.5],
        ["2026-12-03", "2026-12-04"],
    )
    payload = indicator.as_dict()
    assert payload["history_dates"] == ["2026-12-03", "2026-12-04"]
    assert set(payload) == {
        "symbol",
        "label",
        "kind",
        "value",
        "change_pct",
        "source",
        "history",
        "history_dates",
    }
