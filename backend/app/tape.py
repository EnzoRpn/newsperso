"""Ruban continu d'informations (tape) — sans LLM, rafraîchi automatiquement.

Combine les flux principaux configurés et les flux marchés dédiés ; chaque
flux est indépendant : un échec est ignoré (journalisé) sans casser le ruban.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from datetime import UTC, datetime

import httpx

from .config import MARKET_FEEDS
from .feeds import FETCH_TIMEOUT, USER_AGENT, FeedItem, parse_feed

logger = logging.getLogger("newsperso.tape")

TAPE_INTERVAL_MINUTES = 20
TAPE_ITEMS_PER_FEED = 12
TAPE_MAX_ROWS = 400
TAPE_CATEGORIES = ("Éco", "Marchés", "Géopolitique", "Monde")

# Mots-clés (sans accent, minuscules) par catégorie du fil ; testés avec des
# frontières de mot pour éviter les faux positifs ("euro" dans "europe").
_MARCHES_KEYWORDS = (
    "bourse",
    "bourses",
    "cac 40",
    "cac40",
    "wall street",
    "nasdaq",
    "dow jones",
    "s&p",
    "nikkei",
    "ftse",
    "dax",
    "actions",
    "obligation",
    "obligations",
    "dividende",
    "dividendes",
    "rendement",
    "petrole",
    "brent",
    "wti",
    "or noir",
    "gold",
    "cuivre",
    "gaz naturel",
    "crypto",
    "bitcoin",
    "ethereum",
    "ipo",
    "opa",
    "ope",
    "fusion",
    "merger",
    "acquisition",
    "benefice",
    "benefices",
    "earnings",
    "stock",
    "stocks",
    "shares",
    "bond",
    "bonds",
)
_ECO_KEYWORDS = (
    "economie",
    "economique",
    "economy",
    "economic",
    "pib",
    "gdp",
    "inflation",
    "banque centrale",
    "central bank",
    "bce",
    "fed",
    "reserve federale",
    "ecb",
    "boj",
    "chomage",
    "emploi",
    "unemployment",
    "deficit",
    "budget",
    "dette",
    "croissance",
    "recession",
    "taux",
    "interest rate",
    "interest rates",
    "commerce",
    "trade",
    "douane",
    "tarif",
    "tariff",
    "tariffs",
    "taxe",
    "impot",
    "export",
    "importation",
    "pmi",
    "cpi",
    "ipc",
    "salaire",
    "pouvoir d'achat",
    "treasury",
    "opec",
    "jobs",
)
_GEO_KEYWORDS = (
    "guerre",
    "war",
    "warship",
    "warships",
    "conflit",
    "conflits",
    "militaire",
    "military",
    "armee",
    "otan",
    "nato",
    "onu",
    "sanction",
    "sanctions",
    "diplomatie",
    "sommet",
    "summit",
    "missile",
    "cessez-le-feu",
    "cessez le feu",
    "ceasefire",
    "frappe",
    "airstrike",
    "airstrikes",
    "bombardement",
    "drone",
    "espion",
    "ambassade",
    "embassy",
    "annexion",
    "referendum",
    "coup d'etat",
    "putsch",
    "junta",
    "otages",
    "troops",
    "negociations",
    "traite",
    "nuclear",
)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def categorize(title: str) -> str:
    """Classe un titre du fil : Marchés, Éco, Géopolitique, sinon Monde."""
    folded = _fold(title)
    for keywords, category in (
        (_MARCHES_KEYWORDS, "Marchés"),
        (_ECO_KEYWORDS, "Éco"),
        (_GEO_KEYWORDS, "Géopolitique"),
    ):
        for keyword in keywords:
            if re.search(rf"\b{re.escape(keyword)}\b", folded):
                return category
    return "Monde"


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
        for item in result:
            item.category = categorize(item.title)
        items.extend(result)
    epoch = datetime.min.replace(tzinfo=UTC)
    items.sort(key=lambda item: item.published_at or epoch, reverse=True)
    return items
