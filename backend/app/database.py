"""Stockage SQLite des éditions (fichier unique, sauvegarde = copie du fichier)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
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
    finally:
        connection.close()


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
                   explain_title = ?, explain_body = ?, markdown = ?, provider = ?, model = ?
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
                    edition_id,
                ),
            )
        else:
            cursor = connection.execute(
                """INSERT INTO editions
                   (edition_date, created_at, headline, essential, explain_title,
                    explain_body, markdown, provider, model)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
                ),
            )
            edition_id = int(cursor.lastrowid)
        for position, item in enumerate(digest.items):
            connection.execute(
                """INSERT INTO items
                   (edition_id, position, topic, title, summary, source_name, source_url)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    edition_id,
                    position,
                    item.topic,
                    item.title,
                    item.summary,
                    item.source_name,
                    item.source_url,
                ),
            )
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


def get_edition(db_path: Path, edition_id: int) -> dict | None:
    connection = connect(db_path)
    try:
        row = connection.execute(
            "SELECT * FROM editions WHERE id = ?", (edition_id,)
        ).fetchone()
        if row is None:
            return None
        edition = dict(row)
        edition["essential"] = json.loads(edition["essential"])
        items = connection.execute(
            """SELECT topic, title, summary, source_name, source_url
               FROM items WHERE edition_id = ? ORDER BY position""",
            (edition_id,),
        ).fetchall()
        edition["items"] = [dict(item) for item in items]
        return edition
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
