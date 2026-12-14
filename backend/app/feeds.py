"""Collecte des dépêches via des flux RSS publics."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import feedparser
import httpx

logger = logging.getLogger("newsperso.feeds")

ITEMS_PER_FEED = 4
EXCERPT_MAX_CHARS = 240
FETCH_TIMEOUT = 15.0
USER_AGENT = "newsperso/1.0 (self-hosted personal newsletter)"


@dataclass
class FeedItem:
    source: str
    title: str
    url: str
    summary: str = ""
    published: str = ""
    published_at: datetime | None = field(default=None, repr=False)
    category: str = ""
    sources_count: int = 1

    def as_prompt_line(self) -> str:
        parts = [f"- source: {self.source}", f"titre: {self.title}"]
        if self.summary:
            excerpt = self.summary[:EXCERPT_MAX_CHARS]
            parts.append(f"extrait: {excerpt}")
        if self.published:
            parts.append(f"date: {self.published}")
        if self.url:
            parts.append(f"url: {self.url}")
        return " ; ".join(parts)


def _parse_published(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(raw)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def parse_feed(
    content: str | bytes, source: str, max_items: int = ITEMS_PER_FEED
) -> list[FeedItem]:
    parsed = feedparser.parse(content)
    items: list[FeedItem] = []
    for entry in parsed.entries[:max_items]:
        title = (entry.get("title") or "").strip()
        if not title:
            continue
        summary = ""
        if entry.get("summary"):
            summary = entry.summary
        elif entry.get("description"):
            summary = entry.description
        items.append(
            FeedItem(
                source=source,
                title=title,
                url=(entry.get("link") or "").strip(),
                summary=summary,
                published=(
                    entry.get("published") or entry.get("updated") or ""
                ).strip(),
                published_at=_parse_published(
                    entry.get("published") or entry.get("updated") or ""
                ),
            )
        )
    return items


async def fetch_feeds(
    feeds: list[tuple[str, str]] | tuple[tuple[str, str], ...],
) -> list[FeedItem]:
    """Récupère tous les flux ; un flux en échec est ignoré (résilience)."""
    items: list[FeedItem] = []
    async with httpx.AsyncClient(
        timeout=FETCH_TIMEOUT,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for url, source in feeds:
            try:
                response = await client.get(url)
                response.raise_for_status()
                items.extend(parse_feed(response.text, source))
            except httpx.HTTPError as error:
                logger.warning("flux indisponible %s : %s", url, error)
    return items
