"""Ruban continu d'informations (tape) — sans LLM, rafraîchi automatiquement.

Combine les flux principaux configurés et les flux marchés dédiés ; chaque
flux est indépendant : un échec est ignoré (journalisé) sans casser le ruban.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

import httpx

from .config import MARKET_FEEDS
from .feeds import FETCH_TIMEOUT, USER_AGENT, FeedItem, parse_feed

logger = logging.getLogger("newsperso.tape")

TAPE_INTERVAL_MINUTES = 20
TAPE_ITEMS_PER_FEED = 12
TAPE_MAX_ROWS = 400


async def _fetch_one(
    client: httpx.AsyncClient, url: str, source: str
) -> list[FeedItem]:
    try:
        response = await client.get(url)
        response.raise_for_status()
        return parse_feed(response.text, source, max_items=TAPE_ITEMS_PER_FEED)
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("flux %s indisponible pour le ruban : %s", source, error)
        return []


async def fetch_tape(
    feeds: list[tuple[str, str]] | tuple[tuple[str, str], ...],
) -> list[FeedItem]:
    """Collecte les derniers titres de tous les flux (principaux + marchés)."""
    sources = list(feeds) + list(MARKET_FEEDS)
    async with httpx.AsyncClient(
        timeout=FETCH_TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        results = await asyncio.gather(
            *(_fetch_one(client, url, source) for url, source in sources)
        )
    items: list[FeedItem] = []
    for result in results:
        items.extend(result)
    epoch = datetime.min.replace(tzinfo=UTC)
    items.sort(key=lambda item: item.published_at or epoch, reverse=True)
    return items
