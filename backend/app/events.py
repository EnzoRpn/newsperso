"""Calendrier économique hebdomadaire — source publique gratuite (ForexFactory).

Le flux `ff_calendar_thisweek.xml` couvre la semaine en cours ; les heures y
sont exprimées à l'heure de l'US Eastern : elles sont converties en heure de
Paris. Les doublons du flux (même titre, pays et créneau) sont fusionnés en
conservant l'impact le plus fort. Un échec du calendrier ne bloque jamais le
reste de l'application.
"""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

logger = logging.getLogger("newsperso.events")

CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.xml"
CALENDAR_TIMEOUT = 15.0
SOURCE_TIMEZONE = ZoneInfo("America/New_York")
TARGET_TIMEZONE = ZoneInfo("Europe/Paris")

IMPACT_RANK = {"High": 3, "Medium": 2, "Low": 1, "Holiday": 0}


@dataclass(frozen=True)
class CalendarEvent:
    title: str
    country: str
    datetime_iso: str
    time_label: str
    impact: str
    forecast: str
    previous: str
    url: str

    def as_dict(self) -> dict:
        return {
            "title": self.title,
            "country": self.country,
            "datetime_iso": self.datetime_iso,
            "time_label": self.time_label,
            "impact": self.impact,
            "forecast": self.forecast,
            "previous": self.previous,
            "url": self.url,
        }


def _clean(element: ET.Element, tag: str) -> str:
    return (element.findtext(tag) or "").strip()


def _parse_when(date_raw: str, time_raw: str) -> tuple[str, str]:
    """(datetime ISO en heure de Paris, libellé brut de l'heure)."""
    label = time_raw.strip()
    try:
        day = datetime.strptime(date_raw.strip(), "%m-%d-%Y")
    except ValueError:
        return "", label
    # le flux sert parfois « 12:29 pm » (espace avant am/pm) : on le compacte
    try:
        moment = datetime.strptime(label.lower().replace(" ", ""), "%I:%M%p")
    except ValueError:
        return "", label
    local = day.replace(hour=moment.hour, minute=moment.minute, tzinfo=SOURCE_TIMEZONE)
    return local.astimezone(TARGET_TIMEZONE).isoformat(timespec="seconds"), label


def parse_events(content: bytes) -> list[dict]:
    """Parse le XML du calendrier ; dédoublonne et trie chronologiquement."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError as error:
        logger.warning("calendrier économique illisible : %s", error)
        return []
    events: dict[tuple[str, str, str], dict] = {}
    for element in root.iter("event"):
        title = _clean(element, "title")
        if not title:
            continue
        country = _clean(element, "country")
        impact = _clean(element, "impact").capitalize()
        date_raw = _clean(element, "date")
        datetime_iso, time_label = _parse_when(date_raw, _clean(element, "time"))
        event = CalendarEvent(
            title=title,
            country=country,
            datetime_iso=datetime_iso,
            time_label=time_label,
            impact=impact,
            forecast=_clean(element, "forecast"),
            previous=_clean(element, "previous"),
            url=_clean(element, "url"),
        ).as_dict()
        key = (title.casefold(), country, datetime_iso or date_raw)
        best = events.get(key)
        if best is None or IMPACT_RANK.get(impact, 0) > IMPACT_RANK.get(
            best["impact"], 0
        ):
            events[key] = event
    return sorted(
        events.values(),
        key=lambda event: (event["datetime_iso"] == "", event["datetime_iso"]),
    )


async def fetch_calendar(client: httpx.AsyncClient) -> list[dict]:
    """Télécharge et parse le calendrier de la semaine (encodage windows-1252)."""
    response = await client.get(CALENDAR_URL)
    response.raise_for_status()
    return parse_events(response.content)
