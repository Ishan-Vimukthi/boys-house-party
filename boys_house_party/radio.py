"""The room clock, queue, and authoritative playback state."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
import time
import unicodedata
from contextlib import contextmanager
from datetime import datetime, time as dt_time, timedelta
from typing import Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from werkzeug.security import check_password_hash, generate_password_hash

from .db import connect
from .youtube import (
    YOUTUBE_ID_RE,
    MetadataUnavailable,
    VideoRejected,
    fetch_youtube_metadata,
    make_thumbnail_url,
    parse_youtube_url,
)


CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_.-]{3,24}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
WEEK_MS = 7 * 24 * 60 * 60 * 1000
CHAT_TTL_MS = 24 * 60 * 60 * 1000
CHAT_MAX_LENGTH = 240
CHAT_RATE_LIMIT = 5
CHAT_RATE_WINDOW_MS = 10 * 1000


class RadioError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status: int = 400,
        code: str = "bad_request",
        field: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.field = field
        self.headers = headers or {}

    def to_dict(self) -> dict:
        payload = {"error": self.message, "code": self.code}
        if self.field:
            payload["field"] = self.field
        return payload


def latest_reset_boundary_ms(now_ms: int, tz: ZoneInfo, reset_hour: int) -> int:
    """The most recent local ``reset_hour`` at or before ``now_ms``."""

    now = datetime.fromtimestamp(now_ms / 1000, tz=tz)
    candidate = datetime.combine(now.date(), dt_time(hour=reset_hour)).replace(tzinfo=tz)
    if candidate > now:
        previous_day = now.date() - timedelta(days=1)
        candidate = datetime.combine(previous_day, dt_time(hour=reset_hour)).replace(tzinfo=tz)
    return int(candidate.timestamp() * 1000)


def next_reset_ms(now_ms: int, tz: ZoneInfo, reset_hour: int) -> int:
    """The next local ``reset_hour`` strictly after ``now_ms``."""

    now = datetime.fromtimestamp(now_ms / 1000, tz=tz)
    candidate = datetime.combine(now.date(), dt_time(hour=reset_hour)).replace(tzinfo=tz)
    if candidate <= now:
        next_day = now.date() + timedelta(days=1)
        candidate = datetime.combine(next_day, dt_time(hour=reset_hour)).replace(tzinfo=tz)
    return int(candidate.timestamp() * 1000)


def _env_now_ms() -> int:
    return int(time.time() * 1000)


class RadioService:
    def __init__(self, database_path: str, settings: dict, clock=None) -> None:
        self.database_path = database_path
        self.settings = settings
        self.clock = clock or _env_now_ms

        self.timezone_name = str(settings.get("QUEUE_TIMEZONE", "Asia/Colombo"))
        try:
            self.tz = ZoneInfo(self.timezone_name)
        except ZoneInfoNotFoundError as exc:
            raise RuntimeError(
                f"Unknown QUEUE_TIMEZONE '{self.timezone_name}'. "
                "Use an IANA name such as Asia/Colombo."
            ) from exc

        self.reset_hour = int(settings.get("QUEUE_RESET_HOUR", 6))
        if not 0 <= self.reset_hour <= 23:
            raise RuntimeError("QUEUE_RESET_HOUR must be between 0 and 23.")
        self.start_delay_ms = max(0, int(settings.get("TRACK_START_DELAY_MS", 1800)))
        self.max_queue_items = max(1, int(settings.get("MAX_QUEUE_ITEMS", 100)))
        self.max_name_length = max(2, int(settings.get("MAX_NAME_LENGTH", 32)))
        self.max_track_seconds = max(1, int(settings.get("MAX_TRACK_SECONDS", 6 * 60 * 60)))
        self.listener_timeout_seconds = max(2, int(settings.get("LISTENER_TIMEOUT_SECONDS", 15)))
        self.adds_per_minute = max(1, int(settings.get("ADDS_PER_MINUTE", 25)))
        self.metadata_timeout_seconds = max(0.5, float(settings.get("METADATA_TIMEOUT_SECONDS", 5.0)))
        self.error_skip_reports = max(1, int(settings.get("ERROR_SKIP_REPORTS", 2)))
        self.error_skip_grace_ms = max(0, int(settings.get("ERROR_SKIP_GRACE_MS", 8000)))
        self._lock = threading.Lock()
        self._initialize_state()

    # ------------------------------------------------------------------ setup
    def _initialize_state(self) -> None:
        now = self._now()
        with self._lock:
            connection = connect(self.database_path)
            try:
                connection.execute("BEGIN IMMEDIATE")
                exists = connection.execute(
                    "SELECT 1 FROM room_state WHERE id = 1"
                ).fetchone()
                if exists is None:
                    boundary = latest_reset_boundary_ms(now, self.tz, self.reset_hour)
                    connection.execute(
                        "INSERT INTO room_state "
                        "(id, current_item_id, starts_at_ms, revision, last_reset_at_ms, updated_at_ms) "
                        "VALUES (1, NULL, NULL, 0, ?, ?)",
                        (boundary, now),
                    )
                self._tick_locked(connection, now)
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def _now(self) -> int:
        return int(self.clock())

    def now_ms(self) -> int:
        return self._now()

    def revision(self) -> int:
        """Cheap read used by the event stream to notice state changes."""

        connection = connect(self.database_path)
        try:
            row = connection.execute(
                "SELECT revision FROM room_state WHERE id = 1"
            ).fetchone()
            return int(row["revision"]) if row is not None else 0
        finally:
            connection.close()

    def current_timing(self) -> dict | None:
        """Read-only timing for the currently scheduled item (used by SSE)."""

        connection = connect(self.database_path)
        try:
            row = connection.execute(
                "SELECT q.id, r.starts_at_ms, q.duration_seconds "
                "FROM room_state r JOIN queue_items q ON q.id = r.current_item_id "
                "WHERE r.id = 1"
            ).fetchone()
            if row is None:
                return None
            return {
                "item_id": int(row["id"]),
                "starts_at_ms": int(row["starts_at_ms"]),
                "ends_at_ms": int(row["starts_at_ms"]) + int(row["duration_seconds"]) * 1000,
            }
        finally:
            connection.close()

    @contextmanager
    def _write_transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            connection = connect(self.database_path)
            try:
                connection.execute("BEGIN IMMEDIATE")
                yield connection
                connection.commit()
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    # --------------------------------------------------------------- clock tick
    def tick(self, now_ms: int | None = None) -> bool:
        now = self._now() if now_ms is None else int(now_ms)
        with self._write_transaction() as connection:
            return self._tick_locked(connection, now)

    def _tick_locked(self, connection: sqlite3.Connection, now: int) -> bool:
        state = connection.execute("SELECT * FROM room_state WHERE id = 1").fetchone()
        if state is None:
            boundary = latest_reset_boundary_ms(now, self.tz, self.reset_hour)
            connection.execute(
                "INSERT INTO room_state "
                "(id, current_item_id, starts_at_ms, revision, last_reset_at_ms, updated_at_ms) "
                "VALUES (1, NULL, NULL, 0, ?, ?)",
                (boundary, now),
            )
            state = connection.execute("SELECT * FROM room_state WHERE id = 1").fetchone()

        changed = False
        boundary = latest_reset_boundary_ms(now, self.tz, self.reset_hour)
        if boundary > int(state["last_reset_at_ms"]):
            self._reset_locked(connection, boundary, now)
            changed = True
            state = connection.execute("SELECT * FROM room_state WHERE id = 1").fetchone()

        current_id = state["current_item_id"]
        if current_id is not None:
            item = connection.execute(
                "SELECT * FROM queue_items WHERE id = ?", (current_id,)
            ).fetchone()
            if item is None:
                connection.execute(
                    "UPDATE room_state SET current_item_id = NULL, starts_at_ms = NULL, "
                    "revision = revision + 1, updated_at_ms = ? WHERE id = 1",
                    (now,),
                )
                changed = True
            else:
                starts_at = int(state["starts_at_ms"])
                natural_end = starts_at + int(item["duration_seconds"]) * 1000
                error_count = connection.execute(
                    "SELECT COUNT(*) FROM playback_errors WHERE item_id = ?", (current_id,)
                ).fetchone()[0]
                unplayable = error_count >= self.error_skip_reports or (
                    error_count >= 1 and now >= starts_at + self.error_skip_grace_ms
                )
                if now >= natural_end or unplayable:
                    retiring = bool(unplayable and now < natural_end)
                    notice_text = None
                    if retiring:
                        notice_text = (
                            f"Couldn’t play “{item['title']}” — YouTube blocked it here, "
                            "so the room moved on. Try a lyric or audio upload next time."
                        )
                    self._advance_locked(
                        connection,
                        now,
                        current_id,
                        retire_current=retiring,
                        notice_text=notice_text,
                        notice_kind="error",
                    )
                    changed = True

        state = connection.execute("SELECT * FROM room_state WHERE id = 1").fetchone()
        if state["current_item_id"] is None:
            first = connection.execute(
                "SELECT id FROM queue_items ORDER BY id LIMIT 1"
            ).fetchone()
            if first is not None:
                connection.execute(
                    "UPDATE room_state SET current_item_id = ?, starts_at_ms = ?, "
                    "revision = revision + 1, updated_at_ms = ? WHERE id = 1",
                    (first["id"], now + self.start_delay_ms, now),
                )
                changed = True
        return changed

    def _reset_locked(self, connection: sqlite3.Connection, boundary: int, now: int) -> None:
        # Deleting the queue cascades to playback_errors and nulls the current
        # item through the foreign key. IDs keep increasing (AUTOINCREMENT).
        connection.execute("DELETE FROM queue_items")
        connection.execute("DELETE FROM playback_errors")
        connection.execute(
            "UPDATE room_state SET notice_id = notice_id + 1, "
            "notice_text = ?, notice_kind = 'success', notice_at_ms = ? WHERE id = 1",
            ("Fresh queue for a new day. Add the first song!", now),
        )
        connection.execute(
            "UPDATE room_state SET current_item_id = NULL, starts_at_ms = NULL, "
            "revision = revision + 1, last_reset_at_ms = ?, updated_at_ms = ? WHERE id = 1",
            (boundary, now),
        )

    def _advance_locked(
        self,
        connection: sqlite3.Connection,
        now: int,
        current_id: int,
        *,
        retire_current: bool,
        notice_text: str | None = None,
        notice_kind: str = "info",
    ) -> None:
        if retire_current:
            if notice_text:
                connection.execute(
                    "UPDATE room_state SET notice_id = notice_id + 1, notice_text = ?, "
                    "notice_kind = ?, notice_at_ms = ? WHERE id = 1",
                    (notice_text, notice_kind, now),
                )
            connection.execute("DELETE FROM queue_items WHERE id = ?", (current_id,))
        else:
            connection.execute(
                "DELETE FROM playback_errors WHERE item_id = ?", (current_id,)
            )
        next_item = connection.execute(
            "SELECT id FROM queue_items WHERE id > ? ORDER BY id LIMIT 1", (current_id,)
        ).fetchone()
        if next_item is None:
            next_item = connection.execute(
                "SELECT id FROM queue_items ORDER BY id LIMIT 1"
            ).fetchone()
        if next_item is None:
            connection.execute(
                "UPDATE room_state SET current_item_id = NULL, starts_at_ms = NULL, "
                "revision = revision + 1, updated_at_ms = ? WHERE id = 1",
                (now,),
            )
        else:
            connection.execute(
                "UPDATE room_state SET current_item_id = ?, starts_at_ms = ?, "
                "revision = revision + 1, updated_at_ms = ? WHERE id = 1",
                (next_item["id"], now + self.start_delay_ms, now),
            )

    # ---------------------------------------------------------- read + presence
    def state(
        self,
        client_id: str | None = None,
        *,
        now_ms: int | None = None,
        viewer_id: int | None = None,
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        if client_id is not None and not CLIENT_ID_RE.fullmatch(str(client_id)):
            client_id = None
        try:
            viewer_id = int(viewer_id) if viewer_id is not None else None
        except (TypeError, ValueError):
            viewer_id = None
        with self._write_transaction() as connection:
            if client_id:
                connection.execute(
                    "INSERT INTO listeners (client_id, last_seen_ms) VALUES (?, ?) "
                    "ON CONFLICT(client_id) DO UPDATE SET last_seen_ms = excluded.last_seen_ms",
                    (client_id, now),
                )
                connection.execute(
                    "DELETE FROM listeners WHERE last_seen_ms < ?",
                    (now - self.listener_timeout_seconds * 1000,),
                )
            self._tick_locked(connection, now)
            return self._snapshot_locked(connection, now, viewer_id)

    def _snapshot_locked(
        self, connection: sqlite3.Connection, now: int, viewer_id: int | None = None
    ) -> dict:
        state = connection.execute("SELECT * FROM room_state WHERE id = 1").fetchone()
        week_cutoff = now - WEEK_MS
        chat_cutoff = now - CHAT_TTL_MS
        connection.execute(
            "DELETE FROM chat_messages WHERE created_at_ms < ?", (chat_cutoff,)
        )
        connection.execute(
            "DELETE FROM song_likes WHERE liked_at_ms < ?", (week_cutoff,)
        )
        rows = connection.execute("SELECT * FROM queue_items ORDER BY id").fetchall()
        items = [self._serialize_item(row) for row in rows]
        by_id = {item["id"]: item for item in items}

        weekly_likes = {
            row["youtube_id"]: int(row["likes"])
            for row in connection.execute(
                "SELECT youtube_id, COUNT(*) AS likes FROM song_likes "
                "WHERE liked_at_ms >= ? GROUP BY youtube_id",
                (week_cutoff,),
            ).fetchall()
        }
        viewer_likes: set[str] = set()
        if viewer_id is not None:
            viewer_likes = {
                row["youtube_id"]
                for row in connection.execute(
                    "SELECT youtube_id FROM song_likes "
                    "WHERE user_id = ? AND liked_at_ms >= ?",
                    (viewer_id, week_cutoff),
                ).fetchall()
            }
        for item in items:
            item["like_count"] = weekly_likes.get(item["youtube_id"], 0)
            item["liked"] = item["youtube_id"] in viewer_likes

        current = None
        current_id = state["current_item_id"]
        if current_id is not None and current_id in by_id:
            item = by_id[current_id]
            starts_at = int(state["starts_at_ms"])
            current = {
                "item": item,
                "starts_at_ms": starts_at,
                "ends_at_ms": starts_at + int(item["duration_seconds"]) * 1000,
            }

        listeners = connection.execute(
            "SELECT COUNT(*) FROM listeners WHERE last_seen_ms >= ?",
            (now - self.listener_timeout_seconds * 1000,),
        ).fetchone()[0]
        notice = None
        if state["notice_text"]:
            notice = {
                "id": int(state["notice_id"]),
                "text": state["notice_text"],
                "kind": state["notice_kind"] or "info",
                "at_ms": int(state["notice_at_ms"] or 0),
            }
        chat_rows = connection.execute(
            "SELECT id, display_name, body, created_at_ms FROM ("
            "SELECT id, display_name, body, created_at_ms FROM chat_messages "
            "WHERE created_at_ms >= ? ORDER BY id DESC LIMIT 80"
            ") ORDER BY id ASC",
            (chat_cutoff,),
        ).fetchall()
        chat = [
            {
                "id": int(row["id"]),
                "display_name": row["display_name"],
                "body": row["body"],
                "created_at_ms": int(row["created_at_ms"]),
            }
            for row in chat_rows
        ]
        top_song_rows = connection.execute(
            "SELECT s.youtube_id, s.title, s.channel, s.thumbnail_url, "
            "COUNT(*) AS likes FROM song_likes l "
            "JOIN songs s ON s.youtube_id = l.youtube_id "
            "WHERE l.liked_at_ms >= ? GROUP BY s.youtube_id "
            "ORDER BY likes DESC, MAX(l.liked_at_ms) DESC, s.title COLLATE NOCASE "
            "LIMIT 4",
            (week_cutoff,),
        ).fetchall()
        top_songs = [
            {
                "youtube_id": row["youtube_id"],
                "title": row["title"],
                "channel": row["channel"],
                "thumbnail_url": row["thumbnail_url"]
                or make_thumbnail_url(row["youtube_id"]),
                "likes": int(row["likes"]),
            }
            for row in top_song_rows
        ]
        share_rows = connection.execute(
            "SELECT u.id AS user_id, u.display_name AS name, e.youtube_id, "
            "e.shared_at_ms "
            "FROM song_share_events e JOIN users u ON u.id = e.user_id "
            "WHERE e.shared_at_ms >= ?",
            (week_cutoff,),
        ).fetchall()
        profiles: dict[int, dict] = {}
        for row in share_rows:
            user_id = int(row["user_id"])
            name = str(row["name"] or "Listener").strip() or "Listener"
            entry = profiles.setdefault(
                user_id,
                {"name": name, "songs": set(), "last_shared_at_ms": 0},
            )
            entry["name"] = name
            entry["songs"].add(row["youtube_id"])
            entry["last_shared_at_ms"] = max(
                int(entry["last_shared_at_ms"]), int(row["shared_at_ms"])
            )
        for entry in profiles.values():
            entry["likes"] = sum(
                weekly_likes.get(youtube_id, 0) for youtube_id in entry["songs"]
            )
        ordered_profiles = sorted(
            profiles.values(),
            key=lambda entry: (
                -entry["likes"],
                -entry["last_shared_at_ms"],
                entry["name"].casefold(),
            ),
        )
        top_profiles = [
            {
                "name": entry["name"],
                "likes": entry["likes"],
                "shares": len(entry["songs"]),
            }
            for entry in ordered_profiles[:4]
        ]
        return {
            "server_time_ms": now,
            "revision": int(state["revision"]),
            "listeners": int(listeners),
            "queue": items,
            "current": current,
            "notice": notice,
            "chat": chat,
            "top_songs": top_songs,
            "top_profiles": top_profiles,
            "chat_ttl_hours": 24,
            "top_window_days": 7,
            "next_reset_at_ms": next_reset_ms(now, self.tz, self.reset_hour),
            "last_reset_at_ms": int(state["last_reset_at_ms"]),
            "reset_hour": self.reset_hour,
            "timezone": self.timezone_name,
            "start_delay_ms": self.start_delay_ms,
            "queue_limit": self.max_queue_items,
        }

    @staticmethod
    def _serialize_item(row: sqlite3.Row) -> dict:
        youtube_id = row["youtube_id"]
        return {
            "id": int(row["id"]),
            "youtube_id": youtube_id,
            "url": f"https://www.youtube.com/watch?v={youtube_id}",
            "title": row["title"],
            "channel": row["channel"],
            "thumbnail_url": row["thumbnail_url"] or make_thumbnail_url(youtube_id),
            "shared_by": row["shared_by"],
            "added_at_ms": int(row["added_at_ms"]),
            "duration_seconds": int(row["duration_seconds"]),
        }

    # -------------------------------------------------------------- adding songs
    def clean_name(self, raw_name) -> str:
        if not isinstance(raw_name, str):
            raise RadioError("Tell us your name first.", field="name")
        name = unicodedata.normalize("NFKC", raw_name)
        name = "".join(
            ch
            for ch in name
            if ch >= " " and ch not in {"\u200b", "\u200c", "\u200d", "\u2060", "\ufeff"}
            and not ("\u202a" <= ch <= "\u202e")
            and not ("\u2066" <= ch <= "\u2069")
        )
        name = " ".join(name.split())
        if len(name) < 2:
            raise RadioError("Your name needs at least 2 characters.", field="name")
        if len(name) > self.max_name_length:
            raise RadioError(
                f"Keep your name to {self.max_name_length} characters or fewer.",
                field="name",
            )
        return name

    # ---------------------------------------------------------- accounts + auth
    @staticmethod
    def _public_user(row: sqlite3.Row) -> dict:
        return {
            "id": int(row["id"]),
            "username": row["username"],
            "display_name": row["display_name"],
            "email": row["email"] or "",
            "role": row["role"],
            "created_at_ms": int(row["created_at_ms"]),
        }

    def _clean_display_name(self, raw_name, field: str = "display_name") -> str:
        try:
            return self.clean_name(raw_name)
        except RadioError as error:
            raise RadioError(
                error.message,
                status=error.status,
                code=error.code,
                field=field,
            ) from error

    @staticmethod
    def _clean_username(raw_username) -> str:
        if not isinstance(raw_username, str):
            raise RadioError("Choose a username.", field="username")
        username = raw_username.strip().lower()
        if not USERNAME_RE.fullmatch(username):
            raise RadioError(
                "Username must be 3–24 characters using letters, numbers, dots, "
                "dashes or underscores.",
                field="username",
            )
        return username

    @staticmethod
    def _clean_password(raw_password, field: str = "password") -> str:
        if not isinstance(raw_password, str) or not (
            8 <= len(raw_password) <= 128
        ):
            raise RadioError("Password must be 8–128 characters.", field=field)
        return raw_password

    @staticmethod
    def _clean_email(raw_email) -> str:
        if raw_email is None:
            return ""
        if not isinstance(raw_email, str):
            raise RadioError(
                "Enter a valid email address or leave it blank.", field="email"
            )
        email = raw_email.strip().lower()
        if email and (len(email) > 254 or not EMAIL_RE.fullmatch(email)):
            raise RadioError(
                "Enter a valid email address or leave it blank.", field="email"
            )
        return email

    def get_user(self, user_id) -> dict | None:
        try:
            user_id = int(user_id)
        except (TypeError, ValueError):
            return None
        connection = connect(self.database_path)
        try:
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            return self._public_user(row) if row is not None else None
        finally:
            connection.close()

    def _require_user_locked(
        self, connection: sqlite3.Connection, user_id
    ) -> sqlite3.Row:
        row = None
        try:
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?", (int(user_id),)
            ).fetchone()
        except (TypeError, ValueError):
            row = None
        if row is None:
            raise RadioError(
                "Please log in to continue.", status=401, code="auth_required"
            )
        return row

    def _require_admin_locked(
        self, connection: sqlite3.Connection, user_id
    ) -> sqlite3.Row:
        row = self._require_user_locked(connection, user_id)
        if row["role"] != "admin":
            raise RadioError(
                "Only the host admin can do that.",
                status=403,
                code="admin_required",
            )
        return row

    def setup_required(self) -> bool:
        connection = connect(self.database_path)
        try:
            row = connection.execute(
                "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
            ).fetchone()
            return row is None
        finally:
            connection.close()

    def setup_admin(
        self,
        username,
        display_name,
        password,
        email=None,
        *,
        now_ms: int | None = None,
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        username_clean = self._clean_username(username)
        display_clean = self._clean_display_name(display_name)
        password_clean = self._clean_password(password)
        email_clean = self._clean_email(email)
        password_hash = generate_password_hash(password_clean)
        with self._write_transaction() as connection:
            existing_admin = connection.execute(
                "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
            ).fetchone()
            if existing_admin is not None:
                raise RadioError(
                    "The admin account is already set up. Please log in.",
                    status=409,
                    code="setup_complete",
                )
            if connection.execute(
                "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE",
                (username_clean,),
            ).fetchone() is not None:
                raise RadioError(
                    "That username is already taken.",
                    status=409,
                    code="username_taken",
                    field="username",
                )
            if email_clean and connection.execute(
                "SELECT 1 FROM users WHERE email = ? COLLATE NOCASE",
                (email_clean,),
            ).fetchone() is not None:
                raise RadioError(
                    "That email is already registered.",
                    status=409,
                    code="email_taken",
                    field="email",
                )
            cursor = connection.execute(
                "INSERT INTO users "
                "(username, display_name, email, password_hash, role, "
                "created_at_ms, updated_at_ms, last_login_at_ms) "
                "VALUES (?, ?, ?, ?, 'admin', ?, ?, ?)",
                (
                    username_clean,
                    display_clean,
                    email_clean or None,
                    password_hash,
                    now,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?", (int(cursor.lastrowid),)
            ).fetchone()
            return self._public_user(row)

    def register_user(
        self,
        display_name,
        username,
        password,
        email=None,
        *,
        now_ms: int | None = None,
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        display_clean = self._clean_display_name(display_name)
        username_clean = self._clean_username(username)
        password_clean = self._clean_password(password)
        email_clean = self._clean_email(email)
        password_hash = generate_password_hash(password_clean)
        with self._write_transaction() as connection:
            if connection.execute(
                "SELECT 1 FROM users WHERE role = 'admin' LIMIT 1"
            ).fetchone() is None:
                raise RadioError(
                    "The room host still needs to finish setting up the admin account.",
                    status=409,
                    code="setup_required",
                )
            if connection.execute(
                "SELECT 1 FROM users WHERE username = ? COLLATE NOCASE",
                (username_clean,),
            ).fetchone() is not None:
                raise RadioError(
                    "That username is already taken.",
                    status=409,
                    code="username_taken",
                    field="username",
                )
            if email_clean and connection.execute(
                "SELECT 1 FROM users WHERE email = ? COLLATE NOCASE",
                (email_clean,),
            ).fetchone() is not None:
                raise RadioError(
                    "That email is already registered.",
                    status=409,
                    code="email_taken",
                    field="email",
                )
            cursor = connection.execute(
                "INSERT INTO users "
                "(username, display_name, email, password_hash, role, "
                "created_at_ms, updated_at_ms, last_login_at_ms) "
                "VALUES (?, ?, ?, ?, 'user', ?, ?, ?)",
                (
                    username_clean,
                    display_clean,
                    email_clean or None,
                    password_hash,
                    now,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?", (int(cursor.lastrowid),)
            ).fetchone()
            return self._public_user(row)

    def authenticate(
        self, identifier, password, *, now_ms: int | None = None
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        if not isinstance(identifier, str) or not isinstance(password, str):
            raise RadioError(
                "Enter your username/email and password.",
                status=401,
                code="invalid_credentials",
            )
        ident = identifier.strip().lower()
        if not ident or not password:
            raise RadioError(
                "Enter your username/email and password.",
                status=401,
                code="invalid_credentials",
            )
        with self._write_transaction() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE lower(username) = ? "
                "OR (email IS NOT NULL AND email <> '' AND lower(email) = ?)",
                (ident, ident),
            ).fetchone()
            if row is None or not check_password_hash(row["password_hash"], password):
                raise RadioError(
                    "Incorrect username/email or password.",
                    status=401,
                    code="invalid_credentials",
                )
            connection.execute(
                "UPDATE users SET last_login_at_ms = ? WHERE id = ?",
                (now, int(row["id"])),
            )
            return self._public_user(row)

    def update_account(
        self,
        user_id,
        *,
        display_name=None,
        email=None,
        current_password=None,
        new_password=None,
        now_ms: int | None = None,
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        new_display = (
            self._clean_display_name(display_name)
            if display_name is not None
            else None
        )
        new_email = self._clean_email(email) if email is not None else None
        new_password_value = None
        if new_password not in (None, ""):
            new_password_value = self._clean_password(new_password, field="new_password")

        with self._write_transaction() as connection:
            user = self._require_user_locked(connection, user_id)
            uid = int(user["id"])
            old_email = user["email"] or ""
            sensitive = (
                (new_email is not None and new_email != old_email)
                or new_password_value is not None
            )
            if sensitive and (
                not isinstance(current_password, str)
                or not check_password_hash(user["password_hash"], current_password)
            ):
                raise RadioError(
                    "Your current password is incorrect.",
                    status=400,
                    code="invalid_current_password",
                    field="current_password",
                )
            if new_email:
                if connection.execute(
                    "SELECT 1 FROM users WHERE email = ? COLLATE NOCASE AND id <> ?",
                    (new_email, uid),
                ).fetchone() is not None:
                    raise RadioError(
                        "That email is already registered.",
                        status=409,
                        code="email_taken",
                        field="email",
                    )
            if new_display is not None:
                connection.execute(
                    "UPDATE users SET display_name = ?, updated_at_ms = ? WHERE id = ?",
                    (new_display, now, uid),
                )
                connection.execute(
                    "UPDATE queue_items SET shared_by = ? WHERE shared_by_user_id = ?",
                    (new_display, uid),
                )
            if new_email is not None:
                connection.execute(
                    "UPDATE users SET email = ?, updated_at_ms = ? WHERE id = ?",
                    (new_email or None, now, uid),
                )
            if new_password_value is not None:
                connection.execute(
                    "UPDATE users SET password_hash = ?, updated_at_ms = ? WHERE id = ?",
                    (generate_password_hash(new_password_value), now, uid),
                )
            row = connection.execute(
                "SELECT * FROM users WHERE id = ?", (uid,)
            ).fetchone()
            return self._public_user(row)

    def _assert_can_add_locked(
        self, connection: sqlite3.Connection, now: int, ip_hash: str, youtube_id: str | None = None
    ) -> None:
        queue_count = connection.execute("SELECT COUNT(*) FROM queue_items").fetchone()[0]
        if queue_count >= self.max_queue_items:
            raise RadioError(
                "The queue is full for now. Try again after someone's track ends.",
                status=429,
                code="queue_full",
            )
        recent = connection.execute(
            "SELECT COUNT(*) FROM add_events WHERE ip_hash = ? AND created_at_ms > ?",
            (ip_hash, now - 60_000),
        ).fetchone()[0]
        if recent >= self.adds_per_minute:
            raise RadioError(
                "That's a lot of requests. Give it a minute, then add your next pick.",
                status=429,
                code="rate_limited",
                headers={"Retry-After": "60"},
            )
        if youtube_id is not None:
            duplicate = connection.execute(
                "SELECT 1 FROM queue_items WHERE youtube_id = ?", (youtube_id,)
            ).fetchone()
            if duplicate is not None:
                raise RadioError(
                    "That song is already in the queue. Pick another one!",
                    status=409,
                    code="duplicate",
                    field="url",
                )

    def add_track(self, user_id, raw_url, *, ip: str = "unknown", now_ms: int | None = None) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        try:
            youtube_id = parse_youtube_url(raw_url)
        except ValueError as error:
            raise RadioError(str(error), field="url", code="invalid_url") from error
        ip_hash = hashlib.sha256((ip or "unknown").encode("utf-8")).hexdigest()[:32]

        # Cheap pre-checks before making any network calls.
        self.tick(now)
        with self._lock:
            connection = connect(self.database_path)
            try:
                self._require_user_locked(connection, user_id)
                self._assert_can_add_locked(connection, now, ip_hash, youtube_id)
            finally:
                connection.close()

        try:
            metadata = fetch_youtube_metadata(
                youtube_id, timeout=self.metadata_timeout_seconds
            )
        except VideoRejected as error:
            raise RadioError(
                str(error), status=422, code="video_unavailable", field="url"
            ) from error
        except MetadataUnavailable as error:
            raise RadioError(
                str(error), status=503, code="metadata_unavailable", field="url"
            ) from error

        if metadata.duration_seconds > self.max_track_seconds:
            max_hours = self.max_track_seconds / 3600
            limit_text = f"{max_hours:g} hours"
            raise RadioError(
                f"That video is longer than {limit_text}. Pick a song that fits the room.",
                status=422,
                code="too_long",
                field="url",
            )

        with self._write_transaction() as connection:
            self._tick_locked(connection, now)
            user = self._require_user_locked(connection, user_id)
            uid = int(user["id"])
            display_name = user["display_name"]
            self._assert_can_add_locked(connection, now, ip_hash, youtube_id)
            try:
                cursor = connection.execute(
                    "INSERT INTO queue_items "
                    "(youtube_id, title, channel, thumbnail_url, shared_by, "
                    "shared_by_user_id, added_at_ms, duration_seconds) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        youtube_id,
                        metadata.title,
                        metadata.channel,
                        metadata.thumbnail_url,
                        display_name,
                        uid,
                        now,
                        int(metadata.duration_seconds),
                    ),
                )
            except sqlite3.IntegrityError as error:
                raise RadioError(
                    "That song is already in the queue. Pick another one!",
                    status=409,
                    code="duplicate",
                    field="url",
                ) from error
            connection.execute(
                "INSERT INTO songs "
                "(youtube_id, title, channel, thumbnail_url, last_added_at_ms, added_by_name) "
                "VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(youtube_id) DO UPDATE SET "
                "title = excluded.title, channel = excluded.channel, "
                "thumbnail_url = excluded.thumbnail_url, "
                "last_added_at_ms = excluded.last_added_at_ms, "
                "added_by_name = excluded.added_by_name",
                (
                    youtube_id,
                    metadata.title,
                    metadata.channel,
                    metadata.thumbnail_url,
                    now,
                    display_name,
                ),
            )
            connection.execute(
                "INSERT INTO song_share_events "
                "(user_id, display_name, youtube_id, shared_at_ms) VALUES (?, ?, ?, ?)",
                (uid, display_name, youtube_id, now),
            )
            connection.execute(
                "INSERT INTO add_events (ip_hash, created_at_ms) VALUES (?, ?)",
                (ip_hash, now),
            )
            connection.execute(
                "DELETE FROM add_events WHERE created_at_ms < ?", (now - 120_000,)
            )
            connection.execute(
                "UPDATE room_state SET revision = revision + 1, updated_at_ms = ? WHERE id = 1",
                (now,),
            )
            item_id = int(cursor.lastrowid)
            self._tick_locked(connection, now)
            snapshot = self._snapshot_locked(connection, now, uid)
            item = next(
                (entry for entry in snapshot["queue"] if entry["id"] == item_id), None
            )
            return {"item": item, "state": snapshot}

    # ---------------------------------------------------------- likes + chat + admin
    def toggle_song_like(
        self, user_id, youtube_id, *, now_ms: int | None = None
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        if not isinstance(youtube_id, str) or not YOUTUBE_ID_RE.fullmatch(youtube_id):
            raise RadioError("That song isn't available to like.", code="invalid_song")
        with self._write_transaction() as connection:
            user = self._require_user_locked(connection, user_id)
            uid = int(user["id"])
            self._tick_locked(connection, now)
            if connection.execute(
                "SELECT 1 FROM songs WHERE youtube_id = ?", (youtube_id,)
            ).fetchone() is None:
                raise RadioError(
                    "That song isn't available to like.",
                    status=404,
                    code="song_not_found",
                )
            existing = connection.execute(
                "SELECT 1 FROM song_likes WHERE youtube_id = ? AND user_id = ?",
                (youtube_id, uid),
            ).fetchone()
            if existing is None:
                connection.execute(
                    "INSERT INTO song_likes (youtube_id, user_id, liked_at_ms) "
                    "VALUES (?, ?, ?)",
                    (youtube_id, uid, now),
                )
            else:
                connection.execute(
                    "DELETE FROM song_likes WHERE youtube_id = ? AND user_id = ?",
                    (youtube_id, uid),
                )
            connection.execute(
                "UPDATE room_state SET revision = revision + 1, updated_at_ms = ? WHERE id = 1",
                (now,),
            )
            return self._snapshot_locked(connection, now, uid)

    def send_chat(
        self, user_id, raw_body, *, now_ms: int | None = None
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        if not isinstance(raw_body, str):
            raise RadioError("Write a message first.", field="body")
        body = " ".join(raw_body.split())
        if not body:
            raise RadioError("Write a message first.", field="body")
        if len(body) > CHAT_MAX_LENGTH:
            raise RadioError(
                f"Keep messages to {CHAT_MAX_LENGTH} characters or fewer.",
                field="body",
            )
        with self._write_transaction() as connection:
            user = self._require_user_locked(connection, user_id)
            uid = int(user["id"])
            self._tick_locked(connection, now)
            recent = connection.execute(
                "SELECT COUNT(*) FROM chat_messages "
                "WHERE user_id = ? AND created_at_ms > ?",
                (uid, now - CHAT_RATE_WINDOW_MS),
            ).fetchone()[0]
            if recent >= CHAT_RATE_LIMIT:
                raise RadioError(
                    "You're chatting fast — give it a few seconds.",
                    status=429,
                    code="chat_slow_down",
                )
            connection.execute(
                "INSERT INTO chat_messages "
                "(user_id, display_name, body, created_at_ms) VALUES (?, ?, ?, ?)",
                (uid, user["display_name"], body, now),
            )
            connection.execute(
                "UPDATE room_state SET revision = revision + 1, updated_at_ms = ? WHERE id = 1",
                (now,),
            )
            return self._snapshot_locked(connection, now, uid)

    def admin_clear_queue(self, user_id, *, now_ms: int | None = None) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        with self._write_transaction() as connection:
            self._require_admin_locked(connection, user_id)
            self._tick_locked(connection, now)
            connection.execute("DELETE FROM queue_items")
            connection.execute("DELETE FROM playback_errors")
            connection.execute(
                "UPDATE room_state SET notice_id = notice_id + 1, notice_text = ?, "
                "notice_kind = 'info', notice_at_ms = ? WHERE id = 1",
                ("The host cleared the queue. Add the first song!", now),
            )
            connection.execute(
                "UPDATE room_state SET current_item_id = NULL, starts_at_ms = NULL, "
                "revision = revision + 1, updated_at_ms = ? WHERE id = 1",
                (now,),
            )
            return self._snapshot_locked(connection, now, int(user_id))

    def admin_skip_current(self, user_id, *, now_ms: int | None = None) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        with self._write_transaction() as connection:
            self._require_admin_locked(connection, user_id)
            self._tick_locked(connection, now)
            state = connection.execute(
                "SELECT * FROM room_state WHERE id = 1"
            ).fetchone()
            current_id = state["current_item_id"]
            if current_id is None:
                raise RadioError(
                    "There's nothing playing to skip yet.",
                    status=409,
                    code="nothing_playing",
                )
            self._advance_locked(
                connection, now, int(current_id), retire_current=False
            )
            return self._snapshot_locked(connection, now, int(user_id))

    def admin_delete_item(
        self, user_id, item_id, *, now_ms: int | None = None
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        try:
            item_id = int(item_id)
        except (TypeError, ValueError) as error:
            raise RadioError("Invalid item_id.", code="invalid_item") from error
        with self._write_transaction() as connection:
            self._require_admin_locked(connection, user_id)
            self._tick_locked(connection, now)
            item = connection.execute(
                "SELECT * FROM queue_items WHERE id = ?", (item_id,)
            ).fetchone()
            if item is None:
                raise RadioError(
                    "That song has already left the queue.",
                    status=404,
                    code="not_found",
                )
            state = connection.execute(
                "SELECT * FROM room_state WHERE id = 1"
            ).fetchone()
            if state["current_item_id"] == item_id:
                self._advance_locked(
                    connection, now, item_id, retire_current=True
                )
            else:
                connection.execute(
                    "DELETE FROM playback_errors WHERE item_id = ?", (item_id,)
                )
                connection.execute(
                    "DELETE FROM queue_items WHERE id = ?", (item_id,)
                )
                connection.execute(
                    "UPDATE room_state SET revision = revision + 1, "
                    "updated_at_ms = ? WHERE id = 1",
                    (now,),
                )
            return self._snapshot_locked(connection, now, int(user_id))

    # ----------------------------------------------------- player error reports
    def report_player_error(
        self,
        item_id,
        client_id,
        error_code,
        *,
        now_ms: int | None = None,
        viewer_id: int | None = None,
    ) -> dict:
        now = self._now() if now_ms is None else int(now_ms)
        try:
            item_id = int(item_id)
        except (TypeError, ValueError) as error:
            raise RadioError("Invalid item_id.", code="invalid_item") from error
        if not CLIENT_ID_RE.fullmatch(str(client_id or "")):
            raise RadioError("Invalid client_id.", code="invalid_client")
        try:
            code_number = int(error_code)
        except (TypeError, ValueError) as error:
            raise RadioError("Invalid error_code.", code="invalid_error") from error
        if not 1 <= code_number <= 999:
            raise RadioError("Invalid error_code.", code="invalid_error")
        code = str(code_number)

        with self._write_transaction() as connection:
            self._tick_locked(connection, now)
            state = connection.execute("SELECT * FROM room_state WHERE id = 1").fetchone()
            if state["current_item_id"] != item_id:
                return self._snapshot_locked(connection, now, viewer_id)
            exists = connection.execute(
                "SELECT 1 FROM queue_items WHERE id = ?", (item_id,)
            ).fetchone()
            if exists is None:
                return self._snapshot_locked(connection, now, viewer_id)
            connection.execute(
                "INSERT INTO playback_errors (item_id, client_id, code, reported_at_ms) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(item_id, client_id) DO UPDATE SET "
                "code = excluded.code, reported_at_ms = excluded.reported_at_ms",
                (item_id, str(client_id), code, now),
            )
            self._tick_locked(connection, now)
            return self._snapshot_locked(connection, now, viewer_id)
