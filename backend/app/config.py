"""Configuration de newsperso, lue depuis l'environnement (fichier .env accepté)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_FEEDS = (
    ("https://www.lemonde.fr/rss/une.xml", "Le Monde"),
    ("https://www.lemonde.fr/international/rss_full.xml", "Le Monde"),
    ("https://www.lemonde.fr/economie/rss_full.xml", "Le Monde"),
    ("https://www.lefigaro.fr/rss/figaro_international.xml", "Le Figaro"),
    ("https://www.lefigaro.fr/rss/figaro_economie.xml", "Le Figaro"),
    ("https://www.latribune.fr/feed.xml", "La Tribune"),
    ("https://www.theguardian.com/world/rss", "The Guardian"),
    ("https://www.theguardian.com/uk/business/rss", "The Guardian"),
    ("https://feeds.bbci.co.uk/news/world/rss.xml", "BBC News"),
    ("https://feeds.bbci.co.uk/news/business/rss.xml", "BBC News"),
    ("https://www.aljazeera.com/xml/rss/all.xml", "Al Jazeera"),
    ("https://www.cbc.ca/webfeed/rss/rss-world", "CBC News"),
    ("https://asia.nikkei.com/rss/feed/nar", "Nikkei Asia"),
    ("https://www.batimes.com.ar/feed", "Buenos Aires Times"),
    ("https://www.rfi.fr/afrique/rss", "RFI Afrique"),
    ("https://feeds.bbci.co.uk/news/world/africa/rss.xml", "BBC News"),
    ("https://www.theguardian.com/australia-news/rss", "The Guardian"),
    ("https://www.abc.net.au/news/feed/51120/rss.xml", "ABC News"),
)

# Flux dédiés au ruban marchés (terminal d'information) ; les flux principaux
# y sont ajoutés automatiquement.
MARKET_FEEDS = (
    ("https://feeds.content.dowjones.io/public/rss/mw_topstories", "MarketWatch"),
)

REGIONS = (
    "France",
    "Europe",
    "Afrique",
    "Asie",
    "Océanie",
    "Amériques",
    "Monde",
)

TOPICS = (
    "Économie",
    "Géopolitique & diplomatie",
    "Conflits & sécurité",
    "Politique",
    "Société",
    "Science, tech & climat",
    "Culture & médias",
    "Santé",
    "Sport",
)


def _parse_topics(raw: str) -> tuple[str, ...] | None:
    topics = tuple(part.strip() for part in raw.split(",") if part.strip())
    return topics or None


def _load_dotenv(path: Path | None = None) -> None:
    path = path or Path(os.environ.get("ENV_FILE", ".env"))
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def _parse_feeds(raw: str) -> tuple[tuple[str, str], ...] | None:
    parsed = []
    for entry in raw.split(","):
        url, _, name = entry.strip().partition("|")
        if url and name:
            parsed.append((url.strip(), name.strip()))
    return tuple(parsed) or None


@dataclass
class Config:
    host: str = "0.0.0.0"
    port: int = 8420
    data_dir: Path = field(default_factory=lambda: Path("/data"))
    provider: str = "ollama"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "mistral"
    mistral_api_key: str = ""
    mistral_model: str = "mistral-medium-latest"
    max_items: int = 10
    dedupe_days: int = 2
    topics: tuple[str, ...] = TOPICS
    hour: int = 7
    minute: int = 0
    timezone: str = "Europe/Paris"
    generate_on_startup: bool = True
    tape_on_startup: bool = True
    llm_fallback: bool = True
    ntfy_url: str = ""
    ntfy_token: str = ""
    ntfy_event_minutes: int = 30
    retention_days: int = 0
    password: str = ""
    # Briefing vocal Piper (optionnel) : chemin du modèle .onnx dans le conteneur
    piper_voice: str = ""
    feeds: tuple[tuple[str, str], ...] = DEFAULT_FEEDS

    @property
    def db_path(self) -> Path:
        return self.data_dir / "newsperso.db"


def load_config() -> Config:
    _load_dotenv()
    raw_feeds = os.environ.get("NEWS_FEEDS", "").strip()
    feeds = (_parse_feeds(raw_feeds) if raw_feeds else None) or DEFAULT_FEEDS

    provider = os.environ.get("LLM_PROVIDER", "ollama").strip().lower()
    if provider not in {"ollama", "mistral"}:
        provider = "ollama"

    return Config(
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "8420")),
        data_dir=Path(os.environ.get("DATA_DIR", "/data")),
        provider=provider,
        ollama_url=os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/"),
        ollama_model=os.environ.get("OLLAMA_MODEL", "mistral"),
        mistral_api_key=os.environ.get("MISTRAL_API_KEY", ""),
        mistral_model=os.environ.get("MISTRAL_MODEL", "mistral-medium-latest"),
        max_items=max(3, min(20, int(os.environ.get("MAX_ITEMS", "10")))),
        dedupe_days=max(0, int(os.environ.get("DEDUPE_DAYS", "2"))),
        topics=(_parse_topics(os.environ.get("NEWS_TOPICS", "")) or TOPICS),
        hour=int(os.environ.get("NEWSLETTER_HOUR", "7")),
        minute=int(os.environ.get("NEWSLETTER_MINUTE", "0")),
        timezone=os.environ.get("NEWSLETTER_TIMEZONE", "Europe/Paris"),
        generate_on_startup=os.environ.get("GENERATE_ON_STARTUP", "true").lower()
        in {"1", "true", "yes"},
        tape_on_startup=os.environ.get("TAPE_ON_STARTUP", "true").lower()
        in {"1", "true", "yes"},
        llm_fallback=os.environ.get("LLM_FALLBACK", "true").lower()
        in {"1", "true", "yes"},
        ntfy_url=os.environ.get("NTFY_URL", "").strip(),
        ntfy_token=os.environ.get("NTFY_TOKEN", "").strip(),
        ntfy_event_minutes=max(
            5, min(240, int(os.environ.get("NTFY_EVENT_MINUTES", "30")))
        ),
        retention_days=max(0, int(os.environ.get("RETENTION_DAYS", "0"))),
        password=os.environ.get("APP_PASSWORD", "").strip(),
        piper_voice=os.environ.get("PIPER_VOICE", "").strip(),
        feeds=feeds,
    )
