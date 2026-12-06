"""Génération d'une édition : collecte -> synthèse -> rendu -> stockage."""

from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from .config import TOPICS, Config
from .database import get_edition, save_edition, today_key
from .feeds import fetch_feeds
from .llm import Digest, DigestItem, summarize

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


async def generate_edition(config: Config) -> dict:
    """Cycle complet ; renvoie l'édition enregistrée (dict API)."""
    logger.info("génération d'une édition (%s)", config.provider)
    feed_items = await fetch_feeds(list(config.feeds))
    if not feed_items:
        raise RuntimeError(
            "aucune dépêche récupérée : tous les flux sont indisponibles"
        )

    prompt_lines = [item.as_prompt_line() for item in feed_items]
    digest = await summarize(
        prompt_lines,
        config.max_items,
        provider=config.provider,
        ollama_url=config.ollama_url,
        ollama_model=config.ollama_model,
        mistral_api_key=config.mistral_api_key,
        mistral_model=config.mistral_model,
    )

    now = datetime.now(ZoneInfo(config.timezone))
    date_label = format_french_date(now)
    markdown = render_markdown(date_label, digest)
    model = (
        config.mistral_model if config.provider == "mistral" else config.ollama_model
    )
    edition_id = save_edition(
        config.db_path, digest, markdown, config.provider, model, config.timezone
    )
    logger.info(
        "édition %s enregistrée (id=%s)", today_key(config.timezone), edition_id
    )
    return get_edition(config.db_path, edition_id)
