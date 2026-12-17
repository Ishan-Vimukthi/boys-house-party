"""SQLite setup and connection helpers."""

from __future__ import annotations

import os
import secrets
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS queue_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    youtube_id TEXT NOT NULL,
    title TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    thumbnail_url TEXT NOT NULL DEFAULT '',
    shared_by TEXT NOT NULL,
    shared_by_user_id INTEGER,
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

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    display_name TEXT NOT NULL,
    email TEXT COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
    created_at_ms INTEGER NOT NULL,
    updated_at_ms INTEGER NOT NULL,
    last_login_at_ms INTEGER
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email
    ON users(email COLLATE NOCASE)
    WHERE email IS NOT NULL AND email <> '';

CREATE TABLE IF NOT EXISTS songs (
    youtube_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    channel TEXT NOT NULL DEFAULT '',
    thumbnail_url TEXT NOT NULL DEFAULT '',
    last_added_at_ms INTEGER NOT NULL,
    added_by_name TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS song_likes (
    youtube_id TEXT NOT NULL,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    liked_at_ms INTEGER NOT NULL,
    PRIMARY KEY (youtube_id, user_id)
);

CREATE INDEX IF NOT EXISTS ix_song_likes_time ON song_likes(liked_at_ms);

CREATE TABLE IF NOT EXISTS song_share_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    display_name TEXT NOT NULL,
    youtube_id TEXT NOT NULL,
    shared_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_song_share_events_time
    ON song_share_events(shared_at_ms);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id) ON DELETE CASCADE,
    display_name TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_chat_messages_time ON chat_messages(created_at_ms);

CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def connect(database_path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(database_path, timeout=10, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA synchronous = NORMAL")
    return connection


def _backfill_legacy_activity(connection: sqlite3.Connection) -> None:
    """One-time import of the anonymous-era queue into the song catalogue.

    Those old shares had no verified account behind them, so they are kept out
    of the weekly Top Profiles board. Only registered-user shares qualify there.
    """

    marker = "legacy_activity_backfill_v1"
    done = connection.execute(
        "SELECT 1 FROM meta WHERE key = ?", (marker,)
    ).fetchone()
    if done is not None:
        return
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute(
            "INSERT INTO songs "
            "(youtube_id, title, channel, thumbnail_url, last_added_at_ms, added_by_name) "
            "SELECT youtube_id, title, channel, thumbnail_url, added_at_ms, shared_by "
            "FROM queue_items WHERE 1 "
            "ON CONFLICT(youtube_id) DO UPDATE SET "
            "title = excluded.title, channel = excluded.channel, "
            "thumbnail_url = excluded.thumbnail_url, "
            "last_added_at_ms = CASE WHEN excluded.last_added_at_ms > songs.last_added_at_ms "
            "THEN excluded.last_added_at_ms ELSE songs.last_added_at_ms END, "
            "added_by_name = excluded.added_by_name"
        )
        connection.execute(
            "INSERT INTO meta (key, value) VALUES (?, '1') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (marker,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def _remove_legacy_share_events(connection: sqlite3.Connection) -> None:
    """Drop anonymous-era shares that an earlier build put on the profile board."""

    marker = "legacy_share_events_removed_v1"
    if connection.execute("SELECT 1 FROM meta WHERE key = ?", (marker,)).fetchone() is not None:
        return
    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute("DELETE FROM song_share_events WHERE user_id IS NULL")
        connection.execute(
            "INSERT INTO meta (key, value) VALUES (?, '1') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (marker,),
        )
        connection.commit()
    except Exception:
        connection.rollback()
        raise


def get_or_create_secret(database_path: str) -> str:
    connection = connect(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT value FROM meta WHERE key = 'session_secret'"
        ).fetchone()
        if row is None:
            connection.execute(
                "INSERT INTO meta (key, value) VALUES ('session_secret', ?)",
                (secrets.token_hex(32),),
            )
            row = connection.execute(
                "SELECT value FROM meta WHERE key = 'session_secret'"
            ).fetchone()
        connection.commit()
        return str(row["value"])
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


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
        queue_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(queue_items)")
        }
        if "shared_by_user_id" not in queue_columns:
            connection.execute(
                "ALTER TABLE queue_items ADD COLUMN shared_by_user_id INTEGER"
            )
        _backfill_legacy_activity(connection)
        _remove_legacy_share_events(connection)
    finally:
        connection.close()
