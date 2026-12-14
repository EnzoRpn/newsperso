"""Stockage SQLite des éditions (fichier unique, sauvegarde = copie du fichier)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .llm import Digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS editions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edition_date TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    headline TEXT NOT NULL,
    essential TEXT NOT NULL,
    explain_title TEXT NOT NULL,
    explain_body TEXT NOT NULL,
    markdown TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    edition_id INTEGER NOT NULL REFERENCES editions(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    topic TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT ''
);
"""

# Index de recherche plein texte ; FTS5 est absent de certains builds de
# sqlite3 : la recherche est alors simplement désactivée.
FTS_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS editions_fts USING fts5(
    text,
    edition_id UNINDEXED
);
"""

ERROR_SCHEMA = """
CREATE TABLE IF NOT EXISTS error_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    message TEXT NOT NULL,
    code TEXT NOT NULL DEFAULT ''
);
"""

ERROR_COLUMNS_MIGRATIONS = (
    "ALTER TABLE error_log ADD COLUMN code TEXT NOT NULL DEFAULT ''",
)

ERROR_LOG_SIZE = 5

TAPE_SCHEMA = """
CREATE TABLE IF NOT EXISTS news_tape (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL UNIQUE,
    published_at TEXT NOT NULL DEFAULT ''
);
"""

CALENDAR_SCHEMA = """
CREATE TABLE IF NOT EXISTS calendar_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    country TEXT NOT NULL DEFAULT '',
    datetime_iso TEXT NOT NULL DEFAULT '',
    time_label TEXT NOT NULL DEFAULT '',
    impact TEXT NOT NULL DEFAULT '',
    forecast TEXT NOT NULL DEFAULT '',
    previous TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    UNIQUE(title, country, datetime_iso)
);
"""

TAPE_MAX_ROWS = 400
CALENDAR_MAX_LIMIT = 200

TAPE_COLUMNS_MIGRATIONS = (
    "ALTER TABLE news_tape ADD COLUMN category TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE news_tape ADD COLUMN sources_count INTEGER NOT NULL DEFAULT 1",
)

ITEM_COLUMNS_MIGRATIONS = (
    "ALTER TABLE items ADD COLUMN source_summary TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE items ADD COLUMN article TEXT NOT NULL DEFAULT ''",
    "ALTER TABLE items ADD COLUMN region TEXT NOT NULL DEFAULT 'Monde'",
)

EDITION_COLUMNS_MIGRATIONS = (
    "ALTER TABLE editions ADD COLUMN indicators TEXT NOT NULL DEFAULT '[]'",
    "ALTER TABLE editions ADD COLUMN economic_agenda TEXT NOT NULL DEFAULT '[]'",
)


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def init_db(db_path: Path) -> None:
    connection = connect(db_path)
    try:
        with connection:
            connection.executescript(SCHEMA)
            connection.executescript(ERROR_SCHEMA)
            connection.executescript(TAPE_SCHEMA)
            connection.executescript(CALENDAR_SCHEMA)
            for statement in (
                ITEM_COLUMNS_MIGRATIONS
                + EDITION_COLUMNS_MIGRATIONS
                + TAPE_COLUMNS_MIGRATIONS
                + ERROR_COLUMNS_MIGRATIONS
            ):
                try:
                    connection.execute(statement)
                except sqlite3.OperationalError:
                    pass
            try:
                connection.executescript(FTS_SCHEMA)
            except sqlite3.OperationalError:
                pass
    finally:
        connection.close()


def _fts_available(connection: sqlite3.Connection) -> bool:
    try:
        connection.execute("SELECT 1 FROM editions_fts LIMIT 1")
        return True
    except sqlite3.OperationalError:
        return False


def _index_edition(connection: sqlite3.Connection, edition_id: int) -> None:
    try:
        connection.execute(
            "DELETE FROM editions_fts WHERE edition_id = ?", (edition_id,)
        )
        edition = connection.execute(
            "SELECT headline, explain_title, explain_body FROM editions WHERE id = ?",
            (edition_id,),
        ).fetchone()
        if edition is not None:
            connection.execute(
                "INSERT INTO editions_fts (text, edition_id) VALUES (?, ?)",
                (
                    " ".join(
                        (
                            edition["headline"],
                            edition["explain_title"],
                            edition["explain_body"],
                        )
                    ),
                    edition_id,
                ),
            )
        items = connection.execute(
            "SELECT title, summary FROM items WHERE edition_id = ? ORDER BY position",
            (edition_id,),
        ).fetchall()
        for item in items:
            connection.execute(
                "INSERT INTO editions_fts (text, edition_id) VALUES (?, ?)",
                (" ".join((item["title"], item["summary"])), edition_id),
            )
    except sqlite3.OperationalError:
        pass


@contextmanager
def _writer(db_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def today_key(timezone: str = "Europe/Paris") -> str:
    return datetime.now(ZoneInfo(timezone)).strftime("%Y-%m-%d")


def save_edition(
    db_path: Path,
    digest: Digest,
    markdown: str,
    provider: str,
    model: str,
    timezone: str = "Europe/Paris",
    source_summaries: dict[str, str] | None = None,
    indicators: list[dict] | None = None,
    agenda: list[dict] | None = None,
) -> int:
    """Insère (ou remplace) l'édition du jour et renvoie son ID."""
    edition_date = today_key(timezone)
    created_at = datetime.now(ZoneInfo(timezone)).isoformat(timespec="seconds")
    with _writer(db_path) as connection:
        cursor = connection.execute(
            "SELECT id FROM editions WHERE edition_date = ?", (edition_date,)
        )
        row = cursor.fetchone()
        if row is not None:
            edition_id = int(row["id"])
            connection.execute("DELETE FROM items WHERE edition_id = ?", (edition_id,))
            connection.execute(
                """UPDATE editions SET created_at = ?, headline = ?, essential = ?,
                   explain_title = ?, explain_body = ?, markdown = ?, provider = ?, model = ?,
                   indicators = ?, economic_agenda = ?
                   WHERE id = ?""",
                (
                    created_at,
                    digest.headline,
                    json.dumps(digest.essential, ensure_ascii=False),
                    digest.explain_title,
                    digest.explain_body,
                    markdown,
                    provider,
                    model,
                    json.dumps(indicators or [], ensure_ascii=False),
                    json.dumps(agenda or [], ensure_ascii=False),
                    edition_id,
                ),
            )
        else:
            cursor = connection.execute(
                """INSERT INTO editions
                   (edition_date, created_at, headline, essential, explain_title,
                    explain_body, markdown, provider, model, indicators, economic_agenda)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    edition_date,
                    created_at,
                    digest.headline,
                    json.dumps(digest.essential, ensure_ascii=False),
                    digest.explain_title,
                    digest.explain_body,
                    markdown,
                    provider,
                    model,
                    json.dumps(indicators or [], ensure_ascii=False),
                    json.dumps(agenda or [], ensure_ascii=False),
                ),
            )
            edition_id = int(cursor.lastrowid or 0)
        for position, item in enumerate(digest.items):
            connection.execute(
                """INSERT INTO items
                   (edition_id, position, topic, region, title, summary,
                    source_name, source_url, source_summary)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    edition_id,
                    position,
                    item.topic,
                    item.region,
                    item.title,
                    item.summary,
                    item.source_name,
                    item.source_url,
                    (source_summaries or {}).get(item.source_url, ""),
                ),
            )
        _index_edition(connection, edition_id)
    return edition_id


def list_editions(db_path: Path) -> list[dict]:
    connection = connect(db_path)
    try:
        rows = connection.execute(
            """SELECT e.id, e.edition_date, e.created_at, e.headline,
                      (SELECT GROUP_CONCAT(DISTINCT i.topic) FROM items i
                       WHERE i.edition_id = e.id) AS topics,
                      (SELECT COUNT(*) FROM items i WHERE i.edition_id = e.id) AS items_count
               FROM editions e ORDER BY e.edition_date DESC"""
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def delete_old_editions(
    db_path: Path, days: int, timezone: str = "Europe/Paris"
) -> int:
    """Supprime les éditions plus vieilles que `days` jours ; renvoie le total.

    Rétention optionnelle (RETENTION_DAYS) : 0 désactive la purge.
    """
    if days <= 0:
        return 0
    cutoff = (datetime.now(ZoneInfo(timezone)) - timedelta(days=days)).strftime(
        "%Y-%m-%d"
    )
    with _writer(db_path) as connection:
        rows = connection.execute(
            "SELECT id FROM editions WHERE edition_date < ?", (cutoff,)
        ).fetchall()
        if not rows:
            return 0
        ids = [row["id"] for row in rows]
        marks = ",".join("?" for _ in ids)
        connection.execute(
            f"DELETE FROM editions_fts WHERE edition_id IN ({marks})", ids
        )
        connection.execute(f"DELETE FROM items WHERE edition_id IN ({marks})", ids)
        connection.execute(f"DELETE FROM editions WHERE id IN ({marks})", ids)
    return len(ids)


def get_edition(db_path: Path, edition_id: int) -> dict | None:
    connection = connect(db_path)
    try:
        row = connection.execute(
            "SELECT * FROM editions WHERE id = ?", (edition_id,)
        ).fetchone()
        if row is None:
            return None
        edition = dict(row)
        try:
            edition["essential"] = json.loads(edition["essential"])
        except (json.JSONDecodeError, TypeError):
            edition["essential"] = []
        try:
            edition["indicators"] = json.loads(edition.get("indicators") or "[]")
        except (json.JSONDecodeError, TypeError):
            edition["indicators"] = []
        try:
            edition["economic_agenda"] = json.loads(
                edition.get("economic_agenda") or "[]"
            )
        except (json.JSONDecodeError, TypeError):
            edition["economic_agenda"] = []
        items = connection.execute(
            """SELECT id, topic, region, title, summary, source_name, source_url,
                      source_summary, article
               FROM items WHERE edition_id = ? ORDER BY position""",
            (edition_id,),
        ).fetchall()
        edition["items"] = [dict(item) for item in items]
        return edition
    finally:
        connection.close()


def save_tape(
    db_path: Path,
    items: list,
    max_rows: int = TAPE_MAX_ROWS,
) -> int:
    """Ajoute les titres au ruban (dédupliqués par URL) ; renvoie le total."""
    with _writer(db_path) as connection:
        for item in items:
            if not item.url or not item.title:
                continue
            connection.execute(
                """INSERT INTO news_tape (source, title, url, published_at, category,
                                          sources_count)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(url) DO UPDATE SET
                       category = excluded.category,
                       sources_count = MAX(news_tape.sources_count,
                                           excluded.sources_count)""",
                (
                    item.source,
                    item.title,
                    item.url,
                    item.published_at.isoformat(timespec="seconds")
                    if item.published_at
                    else "",
                    item.category,
                    max(1, int(item.sources_count)),
                ),
            )
        connection.execute(
            """DELETE FROM news_tape WHERE id NOT IN (
                   SELECT id FROM news_tape ORDER BY id DESC LIMIT ?
               )""",
            (max_rows,),
        )
        total = connection.execute("SELECT COUNT(*) FROM news_tape").fetchone()[0]
    return int(total)


def get_tape(db_path: Path, limit: int = 100) -> list[dict]:
    connection = connect(db_path)
    try:
        rows = connection.execute(
            """SELECT source, title, url, published_at, category, sources_count
               FROM news_tape
               ORDER BY (published_at = ''), published_at DESC, id DESC
               LIMIT ?""",
            (max(1, min(limit, TAPE_MAX_ROWS)),),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def save_calendar(db_path: Path, events: list[dict]) -> int:
    """Remplace le calendrier de la semaine ; renvoie le nombre d'échéances."""
    with _writer(db_path) as connection:
        connection.execute("DELETE FROM calendar_events")
        for event in events:
            if not event.get("title"):
                continue
            connection.execute(
                """INSERT OR IGNORE INTO calendar_events
                   (title, country, datetime_iso, time_label, impact,
                    forecast, previous, url)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event["title"],
                    event.get("country", ""),
                    event.get("datetime_iso", ""),
                    event.get("time_label", ""),
                    event.get("impact", ""),
                    event.get("forecast", ""),
                    event.get("previous", ""),
                    event.get("url", ""),
                ),
            )
        total = connection.execute("SELECT COUNT(*) FROM calendar_events").fetchone()[0]
    return int(total)


def get_calendar(
    db_path: Path, limit: int = 40, after: str | None = None
) -> list[dict]:
    """Échéances triées chronologiquement ; les horaires inconnus en dernier."""
    connection = connect(db_path)
    try:
        query = """SELECT title, country, datetime_iso, time_label, impact,
                          forecast, previous, url FROM calendar_events"""
        params: list = []
        if after:
            query += " WHERE datetime_iso >= ? OR datetime_iso = ''"
            params.append(after)
        query += " ORDER BY (datetime_iso = ''), datetime_iso ASC, id LIMIT ?"
        params.append(max(1, min(limit, CALENDAR_MAX_LIMIT)))
        rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def recent_headlines(
    db_path: Path, days: int = 2, timezone: str = "Europe/Paris", limit: int = 50
) -> list[str]:
    """Titres des éditions des N derniers jours (aujourd'hui exclu)."""
    if days <= 0:
        return []
    now = datetime.now(ZoneInfo(timezone))
    today = now.strftime("%Y-%m-%d")
    cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    connection = connect(db_path)
    try:
        rows = connection.execute(
            """SELECT i.title FROM items i
               JOIN editions e ON e.id = i.edition_id
               WHERE e.edition_date >= ? AND e.edition_date < ?
               ORDER BY e.edition_date DESC, i.position LIMIT ?""",
            (cutoff, today, limit),
        ).fetchall()
        return [row["title"] for row in rows]
    finally:
        connection.close()


def search_editions(db_path: Path, query: str, limit: int = 30) -> list[dict]:
    """Recherche plein texte dans les archives (FTS5) ; [] si indisponible."""
    tokens = [token for token in query.strip().split() if token]
    if not tokens:
        return []
    match_query = " ".join('"' + token.replace('"', "") + '"' for token in tokens)
    connection = connect(db_path)
    try:
        if not _fts_available(connection):
            return []
        rows = connection.execute(
            """SELECT e.id, e.edition_date, e.headline,
                      snippet(editions_fts, 0, '⟦', '⟧', '…', 14) AS excerpt
               FROM editions_fts f
               JOIN editions e ON e.id = f.edition_id
               WHERE editions_fts MATCH ?
               ORDER BY rank LIMIT ?""",
            (match_query, limit),
        ).fetchall()
        return [dict(row) for row in rows]
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()


def latest_edition_date(db_path: Path) -> str | None:
    connection = connect(db_path)
    try:
        row = connection.execute(
            "SELECT edition_date FROM editions ORDER BY edition_date DESC LIMIT 1"
        ).fetchone()
        return row["edition_date"] if row else None
    finally:
        connection.close()


def record_error(
    db_path: Path,
    message: str,
    timezone: str = "Europe/Paris",
    keep: int = ERROR_LOG_SIZE,
    code: str = "",
) -> None:
    """Enregistre un rapport d'erreur ; seuls les plus récents sont conservés.

    Un message vide est remplacé par un libellé explicite : une entrée muette
    (message vide, sans code) est indiagnostiquable, jamais utile.
    """
    clean_message = (message or "").strip()
    if not clean_message:
        clean_message = f"erreur sans message (code : {code or 'inconnu'})"
    clean_code = (code or "").strip()
    created_at = datetime.now(ZoneInfo(timezone)).isoformat(timespec="seconds")
    with _writer(db_path) as connection:
        connection.execute(
            "INSERT INTO error_log (created_at, message, code) VALUES (?, ?, ?)",
            (created_at, clean_message, clean_code),
        )
        connection.execute(
            """DELETE FROM error_log WHERE id NOT IN
               (SELECT id FROM error_log ORDER BY id DESC LIMIT ?)""",
            (keep,),
        )


def recent_errors(db_path: Path, limit: int = ERROR_LOG_SIZE) -> list[dict]:
    """Les derniers rapports d'erreur, du plus récent au plus ancien."""
    connection = connect(db_path)
    try:
        rows = connection.execute(
            "SELECT id, created_at, message, code FROM error_log ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def get_item(db_path: Path, item_id: int) -> dict | None:
    """Une information précise, avec l'ID de son édition."""
    connection = connect(db_path)
    try:
        row = connection.execute(
            """SELECT id, edition_id, topic, region, title, summary, source_name,
                      source_url, source_summary, article
               FROM items WHERE id = ?""",
            (item_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        connection.close()


def update_item_article(db_path: Path, item_id: int, article: str) -> bool:
    """Met en cache l'article détaillé d'une information."""
    with _writer(db_path) as connection:
        cursor = connection.execute(
            "UPDATE items SET article = ? WHERE id = ?", (article, item_id)
        )
        return cursor.rowcount > 0
