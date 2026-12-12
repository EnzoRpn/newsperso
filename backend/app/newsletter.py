"""Génération d'une édition : collecte -> synthèse -> rendu -> stockage."""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from zoneinfo import ZoneInfo

import httpx

from .config import REGIONS, TOPICS, Config
from .database import get_edition, recent_headlines, save_edition, today_key
from .events import CALENDAR_TIMEOUT, fetch_calendar
from .feeds import FeedItem, fetch_feeds
from .llm import Digest, DigestItem, LLMAuthError, LLMError, summarize
from .market import MARKET_TIMEOUT, USER_AGENT, fetch_indicators
from .tape import corroboration_counts

logger = logging.getLogger("newsperso.newsletter")

FRENCH_MONTHS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)

TOPIC_ORDER = {topic: index for index, topic in enumerate(TOPICS)}

TOPIC_ALIASES = {
    "economie": "Économie",
    "économie": "Économie",
    "bourse": "Économie",
    "géopolitique": "Géopolitique & diplomatie",
    "geopolitique": "Géopolitique & diplomatie",
    "diplomatie": "Géopolitique & diplomatie",
    "international": "Géopolitique & diplomatie",
    "conflit": "Conflits & sécurité",
    "sécurité": "Conflits & sécurité",
    "securite": "Conflits & sécurité",
    "guerre": "Conflits & sécurité",
    "défense": "Conflits & sécurité",
    "politique": "Politique",
    "gouvernement": "Politique",
    "élection": "Politique",
    "société": "Société",
    "societe": "Société",
    "éducation": "Société",
    "science": "Science, tech & climat",
    "techno": "Science, tech & climat",
    "tech": "Science, tech & climat",
    "climat": "Science, tech & climat",
    "environnement": "Science, tech & climat",
    "énergie": "Science, tech & climat",
    "culture": "Culture & médias",
    "cinéma": "Culture & médias",
    "musique": "Culture & médias",
    "médias": "Culture & médias",
    "santé": "Santé",
    "médecine": "Santé",
    "sport": "Sport",
    "football": "Sport",
    "jeux olympiques": "Sport",
}

TOPIC_MATCH_THRESHOLD = 0.55

REGION_ALIASES = {
    "france": "France",
    "paris": "France",
    "hexagone": "France",
    "europe": "Europe",
    "ue": "Europe",
    "union européenne": "Europe",
    "asie": "Asie",
    "chine": "Asie",
    "japon": "Asie",
    "inde": "Asie",
    "corée": "Asie",
    "afrique": "Afrique",
    "maghreb": "Afrique",
    "sahel": "Afrique",
    "océanie": "Océanie",
    "oceanie": "Océanie",
    "australie": "Océanie",
    "nouvelle-zélande": "Océanie",
    "pacifique": "Océanie",
    "amérique": "Amériques",
    "amerique": "Amériques",
    "amériques": "Amériques",
    "etats-unis": "Amériques",
    "états-unis": "Amériques",
    "canada": "Amériques",
    "brésil": "Amériques",
    "bresil": "Amériques",
    "amérique latine": "Amériques",
    "moyen-orient": "Monde",
    "international": "Monde",
    "monde": "Monde",
    "global": "Monde",
}


def normalize_topic(topic: str | None, topics: tuple[str, ...] = TOPICS) -> str:
    """Ramène le thème choisi par le LLM vers la liste canonique (ou « Autre »)."""
    raw = (topic or "").strip()
    if raw in topics:
        return raw
    lower = raw.lower()
    for needle, canonical in TOPIC_ALIASES.items():
        if needle in lower and canonical in topics:
            return canonical
    return "Autre"


def normalize_region(region: str | None) -> str:
    """Ramène la zone choisie par le LLM vers la liste canonique (ou « Monde »)."""
    raw = (region or "").strip()
    if raw in REGIONS:
        return raw
    lower = raw.lower()
    for needle, canonical in REGION_ALIASES.items():
        if re.search(rf"\b{re.escape(needle)}\b", lower):
            return canonical
    return "Monde"


def _best_source_match(
    item: DigestItem, known_items: list[FeedItem]
) -> FeedItem | None:
    best: FeedItem | None = None
    best_score = 0.0
    title_lower = item.title.lower()
    url_tail = item.source_url.rstrip("/").rsplit("/", 1)[-1].lower()
    for known in known_items:
        score = SequenceMatcher(None, title_lower, known.title.lower()).ratio()
        known_tail = known.url.rstrip("/").rsplit("/", 1)[-1].lower()
        if url_tail and known_tail and url_tail == known_tail:
            score = max(score, 0.95)
        if item.source_name and item.source_name == known.source:
            score = min(1.0, score + 0.1)
        if score > best_score:
            best, best_score = known, score
    if best is not None and best_score >= TOPIC_MATCH_THRESHOLD:
        return best
    return None


def sanitize_sources(digest: Digest, feed_items: list[FeedItem]) -> Digest:
    """Remplace ou retire toute URL de source non issue des dépêches collectées."""
    known_urls = {item.url for item in feed_items if item.url}
    known_items = [item for item in feed_items if item.url]
    known_source_names = {item.source for item in feed_items}
    for item in digest.items:
        if item.source_url and item.source_url in known_urls:
            continue
        match = _best_source_match(item, known_items)
        if match is not None:
            item.source_url = match.url
            if not item.source_name or item.source_name not in known_source_names:
                item.source_name = match.source
        else:
            item.source_url = ""
            if item.source_name not in known_source_names:
                item.source_name = ""
    return digest


def post_process(
    digest: Digest,
    feed_items: list[FeedItem],
    topics: tuple[str, ...] = TOPICS,
) -> Digest:
    """Normalise les thèmes et fiabilise les sources avant stockage."""
    for item in digest.items:
        item.topic = normalize_topic(item.topic, topics)
        item.region = normalize_region(item.region)
    return sanitize_sources(digest, feed_items)


TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")
SOURCE_EXCERPT_MAX = 800


def _clean_excerpt(raw: str) -> str:
    """Retire le HTML et compacte un extrait de dépêche pour le contexte."""
    text = TAG_RE.sub(" ", raw or "")
    text = WHITESPACE_RE.sub(" ", text).strip()
    if len(text) > SOURCE_EXCERPT_MAX:
        text = text[:SOURCE_EXCERPT_MAX].rsplit(" ", 1)[0] + " …"
    return text


def format_french_date(now: datetime) -> str:
    return f"{now.day} {FRENCH_MONTHS[now.month - 1]} {now.year}"


def render_markdown(date_label: str, digest: Digest) -> str:
    lines: list[str] = [
        f"# Newsletter Monde — {date_label}",
        "",
        f"**{digest.headline}**",
        "",
        "## L'essentiel",
        "",
    ]
    lines.extend(f"- {point}" for point in digest.essential)
    grouped: dict[str, list[DigestItem]] = {}
    for item in digest.items:
        grouped.setdefault(item.topic, []).append(item)
    for topic in sorted(grouped, key=lambda name: TOPIC_ORDER.get(name, len(TOPICS))):
        lines.extend(["", f"## {topic}", ""])
        for item in grouped[topic]:
            lines.append(f"### {item.title}")
            lines.append("")
            lines.append(item.summary)
            if item.source_url:
                source_name = item.source_name or item.source_url
                lines.append("")
                lines.append(f"Source : [{source_name}]({item.source_url})")
            lines.append("")
    footer = (
        f"Édition du {date_label} — newsperso, synthèse automatique de flux RSS "
        "publics ; chaque information renvoie vers sa source d'origine."
    )
    lines.extend(
        [
            f"## Pour comprendre : {digest.explain_title}",
            "",
            digest.explain_body,
            "",
            "---",
            "",
            footer,
        ]
    )
    return "\n".join(lines).strip() + "\n"


FALLBACK_SUMMARY_MAX = 320
FALLBACK_TITLE_SIMILARITY = 0.82


def _fallback_summary(item: FeedItem) -> str:
    """Extrait 1 à 2 phrases factuelles de la dépêche (aucune invention)."""
    text = _clean_excerpt(item.summary)
    if not text:
        return item.title
    sentences = re.split(r"(?<=[.!?])\s+", text)
    kept: list[str] = []
    length = 0
    for sentence in sentences:
        if not sentence:
            continue
        kept.append(sentence)
        length += len(sentence)
        if length >= 120 or len(kept) == 2:
            break
    summary = " ".join(kept)
    if len(summary) > FALLBACK_SUMMARY_MAX:
        summary = summary[:FALLBACK_SUMMARY_MAX].rsplit(" ", 1)[0] + " …"
    return summary


def _guess_region(item: FeedItem) -> str:
    text = f"{item.title} {item.summary}".lower()
    for needle, canonical in REGION_ALIASES.items():
        if re.search(rf"\b{re.escape(needle)}\b", text):
            return canonical
    return "Monde"


def _guess_topic(item: FeedItem, topics: tuple[str, ...] = TOPICS) -> str:
    text = f"{item.title} {item.summary}".lower()
    best, best_length = "", 0
    for needle, canonical in TOPIC_ALIASES.items():
        if canonical in topics and needle in text and len(needle) > best_length:
            best, best_length = canonical, len(needle)
    return best or "Autre"


def _is_repeat(title: str, headlines: list[str]) -> bool:
    folded = title.strip().lower()
    for headline in headlines:
        if folded == headline.strip().lower():
            return True
        if SequenceMatcher(None, folded, headline.strip().lower()).ratio() >= (
            FALLBACK_TITLE_SIMILARITY
        ):
            return True
    return False


def _fallback_digest(
    feed_items: list[FeedItem],
    max_items: int,
    headlines: list[str],
    date_label: str,
) -> Digest:
    """Édition de secours 100 % locale : dépêches réelles, zéro invention.

    Utilisée quand le moteur de synthèse (Ollama/Mistral) est indisponible :
    les titres et résumés proviennent mot pour mot des dépêches collectées.
    """
    max_per_region = max(2, round(max_items / 3))
    counts: dict[str, int] = {}
    items: list[DigestItem] = []
    # Deux passes : d'abord les dépêches avec résumé (plus riches), puis le reste.
    # Dans chaque passe, les dépêches reprises par plusieurs rédactions passent
    # en premier (corroboration multi-sources, sans LLM).

    def _by_corroboration(candidates: list[FeedItem]) -> list[FeedItem]:
        corroborations = corroboration_counts(
            [candidate.title for candidate in candidates]
        )
        return [
            candidate
            for _, candidate in sorted(
                zip(corroborations, candidates),
                key=lambda pair: pair[0],
                reverse=True,
            )
        ]

    ordered = _by_corroboration(
        [item for item in feed_items if item.summary]
    ) + _by_corroboration([item for item in feed_items if not item.summary])
    for feed in ordered:
        if len(items) >= max_items:
            break
        if not feed.title or not feed.url:
            continue
        if _is_repeat(feed.title, headlines):
            continue
        region = _guess_region(feed)
        if counts.get(region, 0) >= max_per_region:
            continue
        items.append(
            DigestItem(
                topic=_guess_topic(feed),
                region=region,
                title=feed.title,
                summary=_fallback_summary(feed),
                source_name=feed.source,
                source_url=feed.url,
            )
        )
        counts[region] = counts.get(region, 0) + 1
    if not items:
        raise RuntimeError(
            "aucune dépêche exploitable pour l'édition de secours (titres vides)"
        )
    essential = [item.title for item in items[:3]]
    return Digest(
        headline=(
            f"Les informations à retenir ce {date_label} — sélection extraite "
            "des dépêches sources"
        ),
        essential=essential,
        items=items,
        explain_title="Une édition sans synthèse IA, mais sans invention",
        explain_body=(
            "Le moteur de synthèse n'est pas disponible : cette édition est "
            "constituée directement à partir des dépêches publiées par les "
            "rédactions suivies. Chaque titre et chaque résumé sont repris "
            "tels quels des sources d'origine — rien n'est reformulé ni "
            "inventé — et chaque information renvoie vers l'article complet. "
            "La synthèse rédigée reviendra dès que le moteur sera de nouveau "
            "opérationnel ; en attendant, le fil continu, les marchés et le "
            "calendrier économique restent alimentés normalement."
        ),
    )


AGENDA_MAX_EVENTS = 8
AGENDA_IMPACTS = ("High", "Medium")


async def fetch_agenda(timezone: str) -> list[dict]:
    """Échéances économiques majeures d'aujourd'hui et de demain (résilient)."""
    try:
        async with httpx.AsyncClient(
            timeout=CALENDAR_TIMEOUT,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            events = await fetch_calendar(client)
    except (RuntimeError, httpx.HTTPError, ValueError) as error:
        logger.warning("calendrier indisponible pour l'agenda : %s", error)
        return []
    zone = ZoneInfo(timezone)
    now = datetime.now(zone)
    agenda: list[dict] = []
    for event in events:
        raw = event.get("datetime_iso") or ""
        if not raw or event.get("impact") not in AGENDA_IMPACTS:
            continue
        try:
            when = datetime.fromisoformat(raw).astimezone(zone)
        except ValueError:
            continue
        if when.date() > now.date() + timedelta(days=1):
            continue
        local = dict(event)
        local["when"] = when.isoformat(timespec="seconds")
        local["day_offset"] = (when.date() - now.date()).days
        agenda.append(local)
    agenda.sort(key=lambda event: event["when"])
    return agenda[:AGENDA_MAX_EVENTS]


async def generate_edition(config: Config) -> dict:
    """Cycle complet ; renvoie l'édition enregistrée (dict API)."""
    logger.info("génération d'une édition (%s)", config.provider)
    feed_items = await fetch_feeds(list(config.feeds))
    if not feed_items:
        raise RuntimeError(
            "aucune dépêche récupérée : tous les flux sont indisponibles"
        )

    now = datetime.now(ZoneInfo(config.timezone))
    date_label = format_french_date(now)
    prompt_lines = [item.as_prompt_line() for item in feed_items]
    headlines = (
        recent_headlines(
            config.db_path, days=config.dedupe_days, timezone=config.timezone
        )
        if config.dedupe_days > 0
        else []
    )
    fallback_used = False
    try:
        digest = await summarize(
            prompt_lines,
            config.max_items,
            provider=config.provider,
            ollama_url=config.ollama_url,
            ollama_model=config.ollama_model,
            mistral_api_key=config.mistral_api_key,
            mistral_model=config.mistral_model,
            recent_headlines=headlines,
            topics=config.topics,
        )
    except (LLMError, LLMAuthError, httpx.HTTPError) as error:
        if not config.llm_fallback:
            raise
        fallback_used = True
        logger.warning(
            "synthèse LLM impossible (%s) : édition extraite localement (sans IA)",
            error,
        )
        digest = _fallback_digest(feed_items, config.max_items, headlines, date_label)
    digest = post_process(digest, feed_items, config.topics)
    source_summaries = {
        item.url: _clean_excerpt(item.summary)
        for item in feed_items
        if item.url and item.summary
    }
    async with httpx.AsyncClient(
        timeout=MARKET_TIMEOUT, headers={"User-Agent": USER_AGENT}
    ) as client:
        indicators = await fetch_indicators(client)
    agenda = await fetch_agenda(config.timezone)

    if fallback_used:
        markdown = render_markdown(date_label, digest).replace(
            "synthèse automatique",
            "sélection automatique sans IA (moteur de synthèse indisponible)",
        )
        provider, model = "local", "extraction de dépêches (sans IA)"
    else:
        markdown = render_markdown(date_label, digest)
        model = (
            config.mistral_model
            if config.provider == "mistral"
            else config.ollama_model
        )
        provider = config.provider
    edition_id = save_edition(
        config.db_path,
        digest,
        markdown,
        provider,
        model,
        config.timezone,
        source_summaries=source_summaries,
        indicators=indicators,
        agenda=agenda,
    )
    logger.info(
        "édition %s enregistrée (id=%s)", today_key(config.timezone), edition_id
    )
    edition = get_edition(config.db_path, edition_id)
    if edition is None:  # ne devrait jamais arriver juste après l'INSERT
        raise RuntimeError(
            f"édition enregistrée mais illisible au retour (id={edition_id})"
        )
    return edition
