"""SQLite setup and connection helpers."""

from __future__ import annotations

import os
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS queue_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    youtube_id TEXT NOT NULL,
    title TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    thumbnail_url TEXT NOT NULL DEFAULT '',
    shared_by TEXT NOT NULL,
    added_at_ms INTEGER NOT NULL,
    duration_seconds INTEGER NOT NULL CHECK (duration_seconds > 0)
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_queue_items_youtube_id
    ON queue_items(youtube_id);

CREATE TABLE IF NOT EXISTS room_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    current_item_id INTEGER REFERENCES queue_items(id) ON DELETE SET NULL,
    starts_at_ms INTEGER,
    revision INTEGER NOT NULL DEFAULT 0,
    last_reset_at_ms INTEGER NOT NULL DEFAULT 0,
    updated_at_ms INTEGER NOT NULL DEFAULT 0,
    notice_id INTEGER NOT NULL DEFAULT 0,
    notice_text TEXT,
    notice_kind TEXT NOT NULL DEFAULT 'info',
    notice_at_ms INTEGER
);

CREATE TABLE IF NOT EXISTS listeners (
    client_id TEXT PRIMARY KEY,
    last_seen_ms INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS add_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ip_hash TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_add_events_ip_time
    ON add_events(ip_hash, created_at_ms);

CREATE TABLE IF NOT EXISTS playback_errors (
    item_id INTEGER NOT NULL REFERENCES queue_items(id) ON DELETE CASCADE,
    client_id TEXT NOT NULL,
    code TEXT NOT NULL,
    reported_at_ms INTEGER NOT NULL,
    PRIMARY KEY (item_id, client_id)
);
"""


def connect(database_path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(database_path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA synchronous = NORMAL")
    return connection


def init_db(database_path: str) -> None:
    parent = os.path.dirname(os.path.abspath(database_path))
    os.makedirs(parent, exist_ok=True)
    connection = connect(database_path)
    try:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(SCHEMA)
        columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(room_state)")
        }
        for name, definition in (
            ("notice_id", "INTEGER NOT NULL DEFAULT 0"),
            ("notice_text", "TEXT"),
            ("notice_kind", "TEXT NOT NULL DEFAULT 'info'"),
            ("notice_at_ms", "INTEGER"),
        ):
            if name not in columns:
                connection.execute(
                    f"ALTER TABLE room_state ADD COLUMN {name} {definition}"
                )
    finally:
        connection.close()
