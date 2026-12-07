"""Indicateurs économiques du jour via des sources publiques gratuites.

- Changes : Banque centrale européenne, via l'API Frankfurter (sans clé).
- Indices et matières premières : Stooq (CSV quotidien), avec repli
  automatique sur Yahoo Finance si Stooq est indisponible.

Chaque indicateur est indépendant : une source en échec est ignorée
(journalisée) sans bloquer la génération de l'édition.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import httpx

logger = logging.getLogger("newsperso.market")

MARKET_TIMEOUT = 15.0
USER_AGENT = "newsperso/1.0 (self-hosted personal newsletter)"
YAHOO_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0 Safari/537.36"
)
HISTORY_DAYS = 10

FRANKFURTER_BASE = "https://api.frankfurter.dev/v1"
STOOQ_BASE = "https://stooq.com/q/d/l"
YAHOO_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"

FX_SYMBOLS = {
    "USD": "Dollar US (EUR/USD)",
    "GBP": "Livre sterling (EUR/GBP)",
    "CHF": "Franc suisse (EUR/CHF)",
    "CNY": "Yuan (EUR/CNY)",
    "JPY": "Yen (EUR/JPY)",
}

MARKET_ERRORS = (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError)


@dataclass(frozen=True)
class QuoteSpec:
    symbol: str
    yahoo: str
    label: str
    kind: str


INDEX_SPECS = (
    QuoteSpec("^cac", "^FCHI", "CAC 40", "indice"),
    QuoteSpec("^spx", "^GSPC", "S&P 500", "indice"),
    QuoteSpec("^ndx", "^NDX", "Nasdaq 100", "indice"),
    QuoteSpec("^dji", "^DJI", "Dow Jones", "indice"),
    QuoteSpec("^nkx", "^N225", "Nikkei 225", "indice"),
)

COMMODITY_SPECS = (
    QuoteSpec("xauusd", "GC=F", "Or (once)", "matière première"),
    QuoteSpec("cl.f", "CL=F", "Pétrole WTI", "matière première"),
    QuoteSpec("cb.f", "BZ=F", "Pétrole Brent", "matière première"),
)


@dataclass
class Indicator:
    symbol: str
    label: str
    kind: str
    value: float
    change_pct: float | None
    source: str
    history: list[float] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def _history_window() -> tuple[str, str]:
    end = datetime.now(UTC).date()
    start = end - timedelta(days=HISTORY_DAYS)
    return start.isoformat(), end.isoformat()


def _change_pct(closes: list[float]) -> float | None:
    if len(closes) < 2 or not closes[-2]:
        return None
    return round((closes[-1] / closes[-2] - 1) * 100, 2)


async def _fetch_frankfurter(client: httpx.AsyncClient) -> list[Indicator]:
    start, end = _history_window()
    symbols = ",".join(FX_SYMBOLS)
    url = f"{FRANKFURTER_BASE}/{start}..{end}?base=EUR&symbols={symbols}"
    response = await client.get(url)
    response.raise_for_status()
    rates = response.json().get("rates", {})
    dates = sorted(rates)
    if len(dates) < 2:
        raise ValueError("historique de change insuffisant")
    last, previous = rates[dates[-1]], rates[dates[-2]]
    indicators: list[Indicator] = []
    for code, label in FX_SYMBOLS.items():
        value, prior = last.get(code), previous.get(code)
        if not value or not prior:
            continue
        history = [float(rates[date][code]) for date in dates if rates[date].get(code)][
            -8:
        ]
        indicators.append(
            Indicator(
                symbol=code,
                label=label,
                kind="change",
                value=float(value),
                change_pct=round((float(value) / float(prior) - 1) * 100, 2),
                source="Banque centrale européenne (Frankfurter)",
                history=history,
            )
        )
    return indicators


def _parse_stooq_closes(text: str) -> list[float]:
    closes: list[float] = []
    for row in csv.DictReader(io.StringIO(text)):
        try:
            closes.append(float(row["Close"].replace(",", "")))
        except (KeyError, TypeError, ValueError):
            continue
    return closes


async def _fetch_stooq(client: httpx.AsyncClient, spec: QuoteSpec) -> Indicator | None:
    start, end = _history_window()
    url = f"{STOOQ_BASE}/?s={quote(spec.symbol, safe='')}&d1={start}&d2={end}&i=d"
    response = await client.get(url)
    response.raise_for_status()
    closes = _parse_stooq_closes(response.text)
    if len(closes) < 2:
        raise ValueError(f"historique insuffisant pour {spec.symbol}")
    return Indicator(
        symbol=spec.symbol,
        label=spec.label,
        kind=spec.kind,
        value=closes[-1],
        change_pct=_change_pct(closes),
        source="Stooq",
        history=closes[-8:],
    )


async def _fetch_yahoo(client: httpx.AsyncClient, spec: QuoteSpec) -> Indicator:
    response = await client.get(
        f"{YAHOO_BASE}/{quote(spec.yahoo, safe='')}",
        params={"range": "5d", "interval": "1d"},
        headers={"User-Agent": YAHOO_USER_AGENT},
    )
    response.raise_for_status()
    result = response.json()["chart"]["result"][0]
    closes = [
        float(value)
        for value in result["indicators"]["quote"][0]["close"]
        if value is not None
    ]
    if len(closes) < 2:
        raise ValueError(f"historique insuffisant pour {spec.yahoo}")
    return Indicator(
        symbol=spec.yahoo,
        label=spec.label,
        kind=spec.kind,
        value=closes[-1],
        change_pct=_change_pct(closes),
        source="Yahoo Finance",
        history=closes[-8:],
    )


async def _fetch_quote(client: httpx.AsyncClient, spec: QuoteSpec) -> Indicator | None:
    try:
        return await _fetch_stooq(client, spec)
    except MARKET_ERRORS as error:
        logger.info("Stooq indisponible pour %s (%s), repli Yahoo", spec.symbol, error)
    return await _fetch_yahoo(client, spec)


async def fetch_indicators(client: httpx.AsyncClient) -> list[dict]:
    """Collecte tous les indicateurs disponibles ; [] si tout échoue."""
    results: list[Indicator] = []
    try:
        results.extend(await _fetch_frankfurter(client))
    except MARKET_ERRORS as error:
        logger.warning("indicateurs de change indisponibles : %s", error)
    specs = INDEX_SPECS + COMMODITY_SPECS
    outcomes = await asyncio.gather(
        *(_fetch_quote(client, spec) for spec in specs),
        return_exceptions=True,
    )
    for spec, outcome in zip(specs, outcomes):
        if isinstance(outcome, BaseException):
            logger.warning("indicateur %s indisponible : %s", spec.symbol, outcome)
        elif outcome is not None:
            results.append(outcome)
    return [indicator.as_dict() for indicator in results]
