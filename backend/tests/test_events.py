"""Tests du calendrier économique hebdomadaire."""

import httpx
import pytest
from app.events import fetch_calendar, parse_events

EVENTS_XML = """<?xml version="1.0" encoding="windows-1252"?>
<weeklyevents>
  <event>
    <title><![CDATA[Federal Funds Rate]]></title>
    <country><![CDATA[USD]]></country>
    <date><![CDATA[12-09-2026]]></date>
    <time><![CDATA[7:00pm]]></time>
    <impact><![CDATA[High]]></impact>
    <forecast><![CDATA[4.25%]]></forecast>
    <previous><![CDATA[4.00%]]></previous>
    <url><![CDATA[https://www.forexfactory.com/calendar/1]]></url>
  </event>
  <event>
    <title><![CDATA[Inflation de la zone euro (d\xe9cembre)]]></title>
    <country><![CDATA[EUR]]></country>
    <date><![CDATA[12-10-2026]]></date>
    <time><![CDATA[11:00am]]></time>
    <impact><![CDATA[Medium]]></impact>
    <forecast><![CDATA[2.1%]]></forecast>
    <previous><![CDATA[2.0%]]></previous>
    <url><![CDATA[https://www.forexfactory.com/calendar/2]]></url>
  </event>
  <event>
    <title><![CDATA[Federal Funds Rate]]></title>
    <country><![CDATA[USD]]></country>
    <date><![CDATA[12-09-2026]]></date>
    <time><![CDATA[7:00pm]]></time>
    <impact><![CDATA[Low]]></impact>
    <forecast><![CDATA[4.25%]]></forecast>
    <previous><![CDATA[4.00%]]></previous>
    <url><![CDATA[https://www.forexfactory.com/calendar/1-bis]]></url>
  </event>
  <event>
    <title><![CDATA[March\xe9s ferm\xe9s (No\xebl)]]></title>
    <country><![CDATA[All]]></country>
    <date><![CDATA[12-25-2026]]></date>
    <time><![CDATA[All Day]]></time>
    <impact><![CDATA[Holiday]]></impact>
    <forecast><![CDATA[]]></forecast>
    <previous><![CDATA[]]></previous>
    <url><![CDATA[]]></url>
  </event>
  <event>
    <title><![CDATA[Sans horaire lisible]]></title>
    <country><![CDATA[JPY]]></country>
    <date><![CDATA[31-12-2026]]></date>
    <time><![CDATA[Day 1]]></time>
    <impact><![CDATA[Low]]></impact>
    <forecast><![CDATA[]]></forecast>
    <previous><![CDATA[]]></previous>
    <url><![CDATA[]]></url>
  </event>
</weeklyevents>
"""


def test_parse_events_decodes_dedupes_and_sorts() -> None:
    events = parse_events(EVENTS_XML.encode("windows-1252"))
    assert len(events) == 4
    first = events[0]
    assert first["title"] == "Federal Funds Rate"
    assert first["impact"] == "High"
    assert first["country"] == "USD"
    assert first["forecast"] == "4.25%"
    assert first["previous"] == "4.00%"
    assert first["url"] == "https://www.forexfactory.com/calendar/1"
    assert first["time_label"] == "7:00pm"


def test_parse_events_converts_to_paris_time() -> None:
    events = parse_events(EVENTS_XML.encode("windows-1252"))
    # 7:00pm US Eastern (UTC-5 en hiver) -> 1:00 du matin heure de Paris (UTC+1).
    assert events[0]["datetime_iso"] == "2026-12-10T01:00:00+01:00"
    # 11:00am US Eastern -> 17:00 heure de Paris.
    assert events[1]["datetime_iso"] == "2026-12-10T17:00:00+01:00"


def test_parse_events_tolerates_spaced_ampm() -> None:
    """Le flux sert parfois « 12:29 pm » avec espace : l'horaire doit rester lisible."""
    xml = (
        '<?xml version="1.0" encoding="windows-1252"?><weeklyevents><event>'
        "<title><![CDATA[CPI US]]></title><country><![CDATA[USD]]></country>"
        "<date><![CDATA[12-09-2026]]></date><time><![CDATA[8:30 am]]></time>"
        "<impact><![CDATA[High]]></impact><forecast><![CDATA[]]></forecast>"
        "<previous><![CDATA[]]></previous><url><![CDATA[]]></url>"
        "</event></weeklyevents>"
    )
    events = parse_events(xml.encode("windows-1252"))
    assert len(events) == 1
    assert events[0]["datetime_iso"] != ""
    assert events[0]["time_label"] == "8:30 am"


def test_parse_events_keeps_unparsed_schedules_last() -> None:
    events = parse_events(EVENTS_XML.encode("windows-1252"))
    holiday = next(event for event in events if event["impact"] == "Holiday")
    assert holiday["datetime_iso"] == ""
    assert holiday["time_label"] == "All Day"
    assert holiday["title"] == "Marchés fermés (Noël)"
    assert events[-1]["datetime_iso"] == ""
    assert events[-1]["country"] == "JPY"


@pytest.mark.parametrize("content", [b"", b"<weeklyevents><oops"])
def test_parse_events_tolerates_broken_content(content: bytes) -> None:
    assert parse_events(content) == []


async def test_fetch_calendar_parses_live_payload() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=EVENTS_XML.encode("windows-1252"))

    real = httpx.AsyncClient

    async with real(transport=httpx.MockTransport(handler)) as client:
        events = await fetch_calendar(client)
    assert len(events) == 4
    assert events[0]["impact"] == "High"
