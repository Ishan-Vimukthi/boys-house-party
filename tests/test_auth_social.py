from __future__ import annotations

import sqlite3
import json
import re

import pytest

from boys_house_party.db import connect, get_or_create_secret, init_db
from conftest import (
    DEFAULT_ADMIN,
    DEFAULT_USER_PASSWORD,
    ms,
    register_user_client,
    setup_admin_client,
)


def vid(n: int) -> str:
    return f"socialv{n:04d}"[:11]


def add(client, v: str):
    return client.post(
        "/api/queue",
        json={"url": f"https://www.youtube.com/watch?v={v}"},
    )


def test_first_run_admin_setup_and_roles(app_factory):
    app = app_factory()
    guest = app.test_client()
    assert app.extensions["radio"].setup_required() is True
    page = guest.get("/").get_data(as_text=True)
    assert "setup_required" in page
    boot_match = re.search(r"window\.__BHP_BOOT__ = (\{.*?\});", page)
    assert boot_match is not None
    assert json.loads(boot_match.group(1))["setup_required"] is True
    assert 'id="setup-form"' in page

    blocked_register = guest.post(
        "/api/auth/register",
        json={
            "display_name": "Kasun",
            "username": "kasun",
            "password": "UserPass123!",
        },
    )
    assert blocked_register.status_code == 409
    assert blocked_register.get_json()["code"] == "setup_required"

    setup = guest.post(
        "/api/auth/setup",
        json={
            "username": "ishan",
            "display_name": "Ishan",
            "password": "AdminPass123!",
            "email": "ishan@example.com",
        },
    )
    assert setup.status_code == 201, setup.get_json()
    assert setup.get_json()["user"]["role"] == "admin"
    assert guest.get("/api/auth/me").get_json()["user"]["display_name"] == "Ishan"
    assert app.extensions["radio"].setup_required() is False

    second_setup = app.test_client().post(
        "/api/auth/setup",
        json={
            "username": "other",
            "display_name": "Other",
            "password": "OtherPass123!",
        },
    )
    assert second_setup.status_code == 409
    assert second_setup.get_json()["code"] == "setup_complete"

    kasun = register_user_client(app, "Kasun", username="kasun")
    assert kasun.get("/api/auth/me").get_json()["user"]["role"] == "user"
    sneaky = app.test_client().post(
        "/api/auth/register",
        json={
            "display_name": "Sneaky",
            "username": "sneaky",
            "password": "SneakyPass123!",
            "role": "admin",
        },
    )
    assert sneaky.status_code == 201
    assert sneaky.get_json()["user"]["role"] == "user"


def test_login_logout_and_registration_validation(app):
    client = app.test_client()
    registered = client.post(
        "/api/auth/register",
        json={
            "display_name": "Kasun Perera",
            "username": "Kasun",
            "email": "Kasun@Example.com",
            "password": DEFAULT_USER_PASSWORD,
        },
    )
    assert registered.status_code == 201
    body = registered.get_json()["user"]
    assert body["username"] == "kasun"
    assert body["role"] == "user"
    assert "password_hash" not in body and "password" not in body
    assert client.get("/api/state").status_code == 200
    assert client.post("/api/auth/logout", json={}).status_code == 200
    assert client.get("/api/state").status_code == 401
    assert client.get("/api/auth/me").status_code == 401

    wrong = client.post(
        "/api/auth/login", json={"identifier": "kasun", "password": "WrongPass123!"}
    )
    assert wrong.status_code == 401
    assert wrong.get_json()["code"] == "invalid_credentials"
    assert "not found" not in wrong.get_json()["error"].lower()

    by_email = client.post(
        "/api/auth/login",
        json={"identifier": "KASUN@example.com", "password": DEFAULT_USER_PASSWORD},
    )
    assert by_email.status_code == 200
    assert by_email.get_json()["user"]["username"] == "kasun"
    assert client.get("/api/auth/me").get_json()["user"]["role"] == "user"
    assert client.post("/api/auth/logout", json={}).status_code == 200

    admin_login = app.test_client().post(
        "/api/auth/login",
        json={
            "identifier": DEFAULT_ADMIN["username"],
            "password": DEFAULT_ADMIN["password"],
        },
    )
    assert admin_login.status_code == 200
    assert admin_login.get_json()["user"]["role"] == "admin"

    duplicate_username = app.test_client().post(
        "/api/auth/register",
        json={
            "display_name": "Another Kasun",
            "username": "kasun",
            "password": "OtherPass123!",
        },
    )
    assert duplicate_username.status_code == 409
    assert duplicate_username.get_json()["field"] == "username"
    duplicate_email = app.test_client().post(
        "/api/auth/register",
        json={
            "display_name": "Another Person",
            "username": "another",
            "email": "kasun@example.com",
            "password": "OtherPass123!",
        },
    )
    assert duplicate_email.status_code == 409
    assert duplicate_email.get_json()["field"] == "email"

    for payload, field in (
        ({"username": "no", "display_name": "Good Name", "password": "GoodPass123!"}, "username"),
        ({"username": "validname", "display_name": "A", "password": "GoodPass123!"}, "display_name"),
        ({"username": "validname", "display_name": "Good Name", "password": "short"}, "password"),
        ({"username": "validname", "display_name": "Good Name", "password": "GoodPass123!", "email": "nope"}, "email"),
    ):
        response = app.test_client().post("/api/auth/register", json=payload)
        assert response.status_code == 400, response.get_json()
        assert response.get_json()["field"] == field


def test_account_update_requires_password_and_changes_login(app, new_user_client):
    kasun = new_user_client("Kasun", username="kasun")
    added = add(kasun, vid(1))
    assert added.status_code == 201
    assert added.get_json()["item"]["shared_by"] == "Kasun"

    renamed = kasun.post(
        "/api/auth/account",
        json={
            "display_name": "Kasun Perera",
            "email": None,
            "current_password": None,
            "new_password": None,
        },
    )
    assert renamed.status_code == 200
    assert renamed.get_json()["user"]["display_name"] == "Kasun Perera"
    assert kasun.get("/api/state").get_json()["queue"][0]["shared_by"] == "Kasun Perera"

    no_password = kasun.post(
        "/api/auth/account",
        json={
            "display_name": "Kasun Perera",
            "email": "kasun@example.com",
            "current_password": "",
            "new_password": None,
        },
    )
    assert no_password.status_code == 400
    assert no_password.get_json()["field"] == "current_password"

    changed = kasun.post(
        "/api/auth/account",
        json={
            "display_name": "Kasun Perera",
            "email": "kasun@example.com",
            "current_password": DEFAULT_USER_PASSWORD,
            "new_password": "NewSecret456!",
        },
    )
    assert changed.status_code == 200, changed.get_json()
    assert changed.get_json()["user"]["email"] == "kasun@example.com"

    fresh = app.test_client()
    assert fresh.post(
        "/api/auth/login",
        json={"identifier": "kasun", "password": DEFAULT_USER_PASSWORD},
    ).status_code == 401
    assert fresh.post(
        "/api/auth/login",
        json={"identifier": "kasun@example.com", "password": "NewSecret456!"},
    ).status_code == 200


def test_likes_are_per_user_weekly_and_drive_top_songs_and_profiles(
    app, new_user_client, clock, fake_metadata
):
    kasun = new_user_client("Kasun")
    nimal = new_user_client("Nimal")
    chamara = new_user_client("Chamara")
    add(kasun, vid(1))
    add(nimal, vid(2))

    first_like = nimal.post(f"/api/songs/{vid(1)}/like", json={})
    assert first_like.status_code == 200
    state = first_like.get_json()
    item1 = next(item for item in state["queue"] if item["youtube_id"] == vid(1))
    assert item1["like_count"] == 1 and item1["liked"] is True
    assert state["top_songs"][0]["youtube_id"] == vid(1)
    assert state["top_songs"][0]["likes"] == 1
    profiles = {entry["name"]: entry for entry in state["top_profiles"]}
    assert profiles["Kasun"]["likes"] == 1
    assert profiles["Kasun"]["shares"] == 1

    assert chamara.post(f"/api/songs/{vid(1)}/like", json={}).status_code == 200
    others = chamara.post(f"/api/songs/{vid(1)}/like", json={})
    # Chamara toggled off their own like; Nimal's like is still there.
    assert next(
        item for item in others.get_json()["queue"] if item["youtube_id"] == vid(1)
    )["like_count"] == 1
    assert others.get_json()["top_songs"][0]["likes"] == 1

    kasun_like = kasun.post(f"/api/songs/{vid(1)}/like", json={})
    state = kasun_like.get_json()
    assert next(
        item for item in state["queue"] if item["youtube_id"] == vid(1)
    )["liked"] is True
    assert state["top_songs"][0]["likes"] == 2
    assert {entry["name"]: entry for entry in state["top_profiles"]}["Kasun"]["likes"] == 2

    nimal_unlike = nimal.post(f"/api/songs/{vid(1)}/like", json={})
    state = nimal_unlike.get_json()
    assert next(
        item for item in state["queue"] if item["youtube_id"] == vid(1)
    )["like_count"] == 1
    assert next(
        item for item in state["queue"] if item["youtube_id"] == vid(1)
    )["liked"] is False
    assert state["top_songs"][0]["likes"] == 1

    nimal_like2 = nimal.post(f"/api/songs/{vid(2)}/like", json={})
    state = nimal_like2.get_json()
    assert [song["youtube_id"] for song in state["top_songs"]] == [vid(1), vid(2)]
    assert state["top_songs"][1]["likes"] == 1
    profile_map = {entry["name"]: entry for entry in state["top_profiles"]}
    assert profile_map["Kasun"]["likes"] == 1
    assert profile_map["Nimal"]["likes"] == 1

    # The leaderboard is a rolling seven-day window; the daily queue reset
    # has already happened by the time we move to the next week.
    clock.advance(7 * 24 * 60 * 60 * 1000 + 1)
    expired = kasun.get("/api/state").get_json()
    assert expired["top_songs"] == []
    assert expired["top_profiles"] == []
    assert expired["queue"] == []


def test_chat_validates_rate_limits_and_expires_after_24h(
    client, new_user_client, clock
):
    kasun = new_user_client("Kasun")
    empty = kasun.post("/api/chat", json={"body": "   "})
    assert empty.status_code == 400 and empty.get_json()["field"] == "body"
    too_long = kasun.post("/api/chat", json={"body": "x" * 241})
    assert too_long.status_code == 400 and too_long.get_json()["field"] == "body"
    assert kasun.post("/api/chat", data="{", content_type="application/json").status_code == 400

    sent = kasun.post("/api/chat", json={"body": "  hello    room  "})
    assert sent.status_code == 200
    chat = sent.get_json()["chat"]
    assert len(chat) == 1
    assert chat[0]["body"] == "hello room"
    assert chat[0]["display_name"] == "Kasun"
    assert client.get("/api/state").get_json()["chat"][0]["body"] == "hello room"

    for number in range(4):
        response = kasun.post("/api/chat", json={"body": f"quick message {number}"})
        assert response.status_code == 200
    limited = kasun.post("/api/chat", json={"body": "one too many"})
    assert limited.status_code == 429
    assert limited.get_json()["code"] == "chat_slow_down"
    assert len(kasun.get("/api/state").get_json()["chat"]) == 5

    clock.advance(10_001)
    again = kasun.post("/api/chat", json={"body": "back after a pause"})
    assert again.status_code == 200
    clock.advance(24 * 60 * 60 * 1000 + 1)
    after = kasun.get("/api/state").get_json()
    assert after["chat"] == []


def test_legacy_database_is_migrated_without_losing_its_queue(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE queue_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            youtube_id TEXT NOT NULL,
            title TEXT NOT NULL,
            channel TEXT NOT NULL DEFAULT '',
            thumbnail_url TEXT NOT NULL DEFAULT '',
            shared_by TEXT NOT NULL,
            added_at_ms INTEGER NOT NULL,
            duration_seconds INTEGER NOT NULL CHECK (duration_seconds > 0)
        );
        CREATE UNIQUE INDEX ux_queue_items_youtube_id ON queue_items(youtube_id);
        CREATE TABLE room_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            current_item_id INTEGER REFERENCES queue_items(id) ON DELETE SET NULL,
            starts_at_ms INTEGER,
            revision INTEGER NOT NULL DEFAULT 0,
            last_reset_at_ms INTEGER NOT NULL DEFAULT 0,
            updated_at_ms INTEGER NOT NULL DEFAULT 0
        );
        INSERT INTO room_state
            (id, current_item_id, starts_at_ms, revision, last_reset_at_ms, updated_at_ms)
            VALUES (1, 1, 1000, 7, 0, 1000);
        INSERT INTO queue_items
            (youtube_id, title, channel, thumbnail_url, shared_by, added_at_ms, duration_seconds)
            VALUES ('legacyvid01', 'Legacy song', 'Legacy artist', '', 'Ishan', 1000, 180);
        """
    )
    connection.commit()
    connection.close()

    init_db(str(database))
    init_db(str(database))  # idempotent: the backfill marker stops duplicates
    connection = connect(database)
    try:
        queue = connection.execute("SELECT * FROM queue_items").fetchall()
        assert len(queue) == 1
        assert queue[0]["title"] == "Legacy song"
        assert queue[0]["shared_by"] == "Ishan"
        assert queue[0]["shared_by_user_id"] is None
        assert queue[0]["youtube_id"] == "legacyvid01"
        assert connection.execute("SELECT revision FROM room_state WHERE id = 1").fetchone()[0] == 7
        assert connection.execute("SELECT COUNT(*) FROM songs").fetchone()[0] == 1
        # Anonymous-era shares are not placed on the account-only Top Profiles board.
        assert connection.execute("SELECT COUNT(*) FROM song_share_events").fetchone()[0] == 0
        assert connection.execute("SELECT value FROM meta WHERE key = 'legacy_activity_backfill_v1'").fetchone()[0] == "1"
        assert connection.execute(
            "SELECT value FROM meta WHERE key = 'legacy_share_events_removed_v1'"
        ).fetchone()[0] == "1"
        assert connection.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
    finally:
        connection.close()

    first_secret = get_or_create_secret(str(database))
    assert len(first_secret) == 64
    assert get_or_create_secret(str(database)) == first_secret


def test_top_profiles_show_registered_sharers_only_and_rank_by_hearts(
    app, new_user_client, clock, fake_metadata
):
    kasun = new_user_client("Kasun")
    nimal = new_user_client("Nimal")
    tharindu = new_user_client("Tharindu")
    add(kasun, vid(1))
    add(nimal, vid(2))
    add(tharindu, vid(3))

    # Simulate an anonymous name left behind by the old migration. It must never
    # appear in Top Profiles, even while its song/queue row still exists.
    connection = connect(app.config["DATABASE_PATH"])
    try:
        connection.execute(
            "INSERT INTO song_share_events "
            "(user_id, display_name, youtube_id, shared_at_ms) VALUES (NULL, ?, ?, ?)",
            ("Youtube Music", "legacyvid01", clock.now_ms),
        )
    finally:
        connection.close()
    unliked = kasun.get("/api/state").get_json()
    listed = [entry["name"] for entry in unliked["top_profiles"]]
    assert listed == ["Kasun", "Nimal", "Tharindu"]
    assert "Youtube Music" not in listed
    assert all(entry["likes"] == 0 for entry in unliked["top_profiles"])

    # Put real hearts on the songs: Kasun's song gets two, Nimal's gets one.
    for liker in (nimal, tharindu):
        assert liker.post(f"/api/songs/{vid(1)}/like", json={}).status_code == 200
    assert kasun.post(f"/api/songs/{vid(2)}/like", json={}).status_code == 200
    state = tharindu.get("/api/state").get_json()
    assert [entry["name"] for entry in state["top_profiles"]] == [
        "Kasun",
        "Nimal",
        "Tharindu",
    ]
    assert [entry["likes"] for entry in state["top_profiles"]] == [2, 1, 0]
    assert len(state["top_profiles"]) == 3


def test_top_profiles_ties_go_to_the_most_recent_sharer(
    app, new_user_client, clock, fake_metadata
):
    ama = new_user_client("Ama")
    bimal = new_user_client("Bimal")
    add(ama, vid(1))
    clock.advance(1000)
    add(bimal, vid(2))
    state = ama.get("/api/state").get_json()
    assert [entry["name"] for entry in state["top_profiles"]] == ["Bimal", "Ama"]
    assert [entry["likes"] for entry in state["top_profiles"]] == [0, 0]


def test_leaderboard_cleanup_removes_only_anonymous_share_rows(tmp_path):
    database = tmp_path / "leaderboard-cleanup.sqlite3"
    init_db(str(database))
    connection = connect(database)
    try:
        connection.execute(
            "INSERT INTO users "
            "(username, display_name, email, password_hash, role, "
            "created_at_ms, updated_at_ms) VALUES "
            "('kasun', 'Kasun', NULL, 'test-hash', 'user', 1000, 1000)"
        )
        user_id = connection.execute(
            "SELECT id FROM users WHERE username = 'kasun'"
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO song_share_events "
            "(user_id, display_name, youtube_id, shared_at_ms) VALUES "
            "(NULL, 'Youtube Music', 'legacyvid01', 1000), "
            "(?, 'Kasun', 'realvid0001', 1000)",
            (user_id,),
        )
        # Pretend this database was migrated by the build that still copied
        # anonymous names onto the board; deleting the marker re-arms cleanup.
        connection.execute(
            "DELETE FROM meta WHERE key = 'legacy_share_events_removed_v1'"
        )
    finally:
        connection.close()

    init_db(str(database))
    init_db(str(database))
    connection = connect(database)
    try:
        rows = connection.execute(
            "SELECT user_id, display_name FROM song_share_events"
        ).fetchall()
        assert [(row["user_id"], row["display_name"]) for row in rows] == [
            (user_id, "Kasun")
        ]
        assert connection.execute(
            "SELECT value FROM meta WHERE key = 'legacy_share_events_removed_v1'"
        ).fetchone()[0] == "1"
    finally:
        connection.close()


def test_password_hashes_never_appear_in_responses(admin_client):
    for client, url in (
        (admin_client, "/api/auth/me"),
        (admin_client, "/api/state"),
        (admin_client, "/"),
    ):
        response = client.get(url)
        assert "AdminPass123!" not in response.get_data(as_text=True)
        assert "scrypt:" not in response.get_data(as_text=True)
        assert "pbkdf2:" not in response.get_data(as_text=True)
