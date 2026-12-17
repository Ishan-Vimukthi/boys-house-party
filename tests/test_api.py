from __future__ import annotations

import json

from conftest import DEFAULT_ADMIN, DEFAULT_USER_PASSWORD, register_user_client


def video_id(n: int) -> str:
    return f"apivid{n:05d}"[:11]


def watch_url(vid: str) -> str:
    return f"https://www.youtube.com/watch?v={vid}"


def add(client, vid: str):
    return client.post("/api/queue", json={"url": watch_url(vid)})


def test_guest_sees_login_and_signed_in_user_sees_new_room(app, client):
    guest = app.test_client()
    guest_page = guest.get("/")
    assert guest_page.status_code == 200
    assert guest_page.headers["Cache-Control"] == "no-store"
    guest_html = guest_page.get_data(as_text=True)
    assert "Boys House Party" in guest_html
    assert "window.__BHP_BOOT__" in guest_html
    assert "Sign in to the room" in guest_html
    assert "setup_required" in guest_html
    assert guest.get("/api/state").status_code == 401
    assert guest.get("/api/auth/me").status_code == 401
    assert guest.post("/api/chat", json={"body": "hi"}).status_code == 401

    page = client.get("/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Boys House Party" in html
    assert "window.__BHP_BOOT__" in html
    assert "Tap to listen live" in html
    assert 'id="add-form"' in html
    assert "Top Profiles" in html
    assert "Public Chat" in html
    assert "Top Song" in html
    assert "Chat clears itself in 24 hours." in html
    assert 'id="admin-bar"' in html
    assert page.headers["Cache-Control"] == "no-store"
    assert page.headers["X-Content-Type-Options"] == "nosniff"


def test_state_heartbeat_tracks_listeners(client, clock):
    response = client.get("/api/state")
    assert response.status_code == 200
    body = response.get_json()
    assert body["queue"] == [] and body["current"] is None
    assert body["server_time_ms"] == clock.now_ms
    assert body["reset_hour"] == 6 and body["timezone"] == "Asia/Colombo"
    assert body["chat"] == [] and body["top_profiles"] == [] and body["top_songs"] == []
    assert body["top_window_days"] == 7 and body["chat_ttl_hours"] == 24

    first = client.post("/api/state", json={"client_id": "browser-alpha"})
    assert first.get_json()["listeners"] == 1
    both = client.post("/api/state", json={"client_id": "browser-beta"})
    assert both.get_json()["listeners"] == 2
    again = client.post("/api/state", json={"client_id": "browser-alpha"})
    assert again.get_json()["listeners"] == 2
    invalid = client.post("/api/state", json={"client_id": "bad id"})
    assert invalid.status_code == 200
    assert invalid.get_json()["listeners"] == 2


def test_add_song_flow_and_server_clock(new_user_client, clock, fake_metadata):
    kasun = new_user_client("Kasun")
    nimal = new_user_client("Nimal")
    response = add(kasun, video_id(1))
    assert response.status_code == 201
    body = response.get_json()
    item = body["item"]
    state = body["state"]
    assert item["title"] == f"Test song {video_id(1)}"
    assert item["channel"] == "Test Channel"
    assert item["shared_by"] == "Kasun"
    assert item["duration_seconds"] == 10
    assert item["url"] == watch_url(video_id(1))
    assert item["like_count"] == 0 and item["liked"] is False
    assert state["current"]["item"]["id"] == item["id"]
    assert state["current"]["starts_at_ms"] == clock.now_ms + 1800
    assert state["current"]["ends_at_ms"] == clock.now_ms + 1800 + 10_000
    assert len(state["queue"]) == 1
    assert kasun.get("/api/state").get_json()["current"]["item"]["shared_by"] == "Kasun"

    second = add(nimal, video_id(2))
    assert second.status_code == 201
    second_state = second.get_json()["state"]
    assert len(second_state["queue"]) == 2
    assert second_state["queue"][1]["shared_by"] == "Nimal"
    assert second_state["revision"] > state["revision"]
    assert second_state["current"]["item"]["id"] == item["id"]


def test_add_song_accepts_share_links_and_unicode_names(new_user_client, fake_metadata):
    for index, (name, url) in enumerate(
        [
            ("කසුන්", f"https://youtu.be/{video_id(1)}?si=abc"),
            ("Nimal Perera", f"https://www.youtube.com/shorts/{video_id(2)}"),
        ]
    ):
        client = new_user_client(name)
        response = client.post("/api/queue", json={"url": url})
        assert response.status_code == 201, response.get_json()
        assert response.get_json()["item"]["shared_by"] == name
    queue = client.get("/api/state").get_json()["queue"]
    assert [item["shared_by"] for item in queue] == ["කසුන්", "Nimal Perera"]


def test_invalid_add_requests_return_json_errors(client, fake_metadata):
    not_json = client.post("/api/queue", data="hello", content_type="text/plain")
    assert not_json.status_code == 415
    assert not_json.get_json()["code"] == "unsupported_media_type"

    bad_json = client.post("/api/queue", data="{", content_type="application/json")
    assert bad_json.status_code == 400
    assert bad_json.get_json()["code"] == "invalid_json"

    bad_url = client.post("/api/queue", json={"url": "https://vimeo.com/1"})
    assert bad_url.status_code == 400
    assert bad_url.get_json()["field"] == "url"
    assert fake_metadata.calls == []

    assert add(client, video_id(1)).status_code == 201
    duplicate = add(client, video_id(1))
    assert duplicate.status_code == 409
    assert duplicate.get_json()["code"] == "duplicate"
    assert len(fake_metadata.calls) == 1


def test_metadata_failures_return_helpful_statuses(client, fake_metadata):
    fake_metadata.unavailable.add(video_id(1))
    unavailable = add(client, video_id(1))
    assert unavailable.status_code == 503
    assert unavailable.get_json()["code"] == "metadata_unavailable"
    assert unavailable.get_json()["field"] == "url"

    fake_metadata.unavailable.clear()
    fake_metadata.rejected.add(video_id(2))
    rejected = add(client, video_id(2))
    assert rejected.status_code == 422
    assert rejected.get_json()["code"] == "video_unavailable"
    assert client.get("/api/state").get_json()["queue"] == []


def test_auto_advance_and_loop_through_api(client, clock, fake_metadata):
    first = add(client, video_id(1)).get_json()["item"]
    second = add(client, video_id(2)).get_json()["item"]
    state = client.get("/api/state").get_json()
    first_start = state["current"]["starts_at_ms"]

    clock.set(first_start + 10_000)
    state = client.get("/api/state").get_json()
    assert state["current"]["item"]["id"] == second["id"]
    second_start = state["current"]["starts_at_ms"]
    assert second_start == clock.now_ms + 1800

    clock.set(second_start + 10_000)
    state = client.get("/api/state").get_json()
    assert state["current"]["item"]["id"] == first["id"]
    assert state["current"]["starts_at_ms"] == clock.now_ms + 1800
    assert len(state["queue"]) == 2


def test_admin_skip_delete_and_clear_work_while_normal_users_are_blocked(
    app, admin_client, new_user_client, clock, fake_metadata
):
    kasun = new_user_client("Kasun")
    nimal = new_user_client("Nimal")
    tharindu = new_user_client("Tharindu")
    first = add(kasun, video_id(1)).get_json()["item"]
    second = add(nimal, video_id(2)).get_json()["item"]
    third = add(tharindu, video_id(3)).get_json()["item"]

    for stranger in (kasun, nimal):
        skip = stranger.post("/api/admin/skip", json={})
        clear = stranger.post("/api/admin/clear", json={})
        delete = stranger.delete(f"/api/admin/queue/{second['id']}")
        assert (skip.status_code, clear.status_code, delete.status_code) == (403, 403, 403)
        assert skip.get_json()["code"] == "admin_required"
    untouched = kasun.get("/api/state").get_json()
    assert [item["id"] for item in untouched["queue"]] == [first["id"], second["id"], third["id"]]
    assert untouched["current"]["item"]["id"] == first["id"]

    skipped = admin_client.post("/api/admin/skip", json={})
    assert skipped.status_code == 200
    assert skipped.get_json()["current"]["item"]["id"] == second["id"]
    assert skipped.get_json()["current"]["starts_at_ms"] == clock.now_ms + 1800
    assert [item["id"] for item in skipped.get_json()["queue"]] == [first["id"], second["id"], third["id"]]

    skipped_twice = admin_client.post("/api/admin/skip", json={})
    assert skipped_twice.get_json()["current"]["item"]["id"] == third["id"]

    removed_middle = admin_client.delete(f"/api/admin/queue/{second['id']}")
    assert removed_middle.status_code == 200
    assert [item["id"] for item in removed_middle.get_json()["queue"]] == [first["id"], third["id"]]
    assert removed_middle.get_json()["current"]["item"]["id"] == third["id"]

    removed_current = admin_client.delete(f"/api/admin/queue/{third['id']}")
    assert removed_current.status_code == 200
    body = removed_current.get_json()
    assert [item["id"] for item in body["queue"]] == [first["id"]]
    assert body["current"]["item"]["id"] == first["id"]

    cleared = admin_client.post("/api/admin/clear", json={})
    assert cleared.status_code == 200
    cleared_body = cleared.get_json()
    assert cleared_body["queue"] == [] and cleared_body["current"] is None
    assert cleared_body["notice"]["kind"] == "info"
    assert "cleared the queue" in cleared_body["notice"]["text"]
    assert cleared_body["revision"] > body["revision"]

    no_current = admin_client.post("/api/admin/skip", json={})
    assert no_current.status_code == 409
    assert no_current.get_json()["code"] == "nothing_playing"
    assert admin_client.post("/api/admin/clear", json={}).status_code == 200
    missing = admin_client.delete(f"/api/admin/queue/{first['id']}")
    assert missing.status_code == 404 and missing.get_json()["code"] == "not_found"
    assert kasun.post("/api/admin/clear", json={}).status_code == 403
    # A normal listener can't use the old anonymous skip routes either.
    assert kasun.post("/api/skip").status_code == 404
    assert kasun.delete(f"/api/queue/{first['id']}").status_code == 404


def test_daily_six_am_reset_keeps_weekly_stats_through_api(client, clock, fake_metadata):
    first = add(client, video_id(1)).get_json()["item"]
    liked = client.post(f"/api/songs/{video_id(1)}/like", json={})
    assert liked.status_code == 200
    assert liked.get_json()["top_songs"][0]["likes"] == 1
    clock.set(ms("2026-12-17T05:59:59+05:30"))
    before = client.get("/api/state").get_json()
    assert len(before["queue"]) == 1 and before["current"]["item"]["id"] == first["id"]

    clock.set(ms("2026-12-17T06:00:00+05:30"))
    after = client.get("/api/state").get_json()
    assert after["queue"] == [] and after["current"] is None
    assert after["notice"]["kind"] == "success"
    assert after["next_reset_at_ms"] == ms("2026-12-18T06:00:00+05:30")
    # The queue reset is fresh, but likes and the weekly chart survive it.
    assert after["top_songs"][0]["title"] == f"Test song {video_id(1)}"
    assert after["top_songs"][0]["likes"] == 1
    assert after["top_profiles"][0]["name"] == "Tester"

    new_item = add(client, video_id(2)).get_json()["item"]
    assert new_item["id"] > first["id"]
    assert client.get("/api/state").get_json()["current"]["item"]["id"] == new_item["id"]


def test_player_error_api_requires_two_clients_by_default(client, clock, fake_metadata):
    fake_metadata.durations[video_id(1)] = 60
    fake_metadata.durations[video_id(2)] = 60
    first = add(client, video_id(1)).get_json()["item"]
    second = add(client, video_id(2)).get_json()["item"]
    clock.advance(3800)

    body_one = {
        "item_id": first["id"],
        "client_id": "client-alpha",
        "error_code": 150,
    }
    one = client.post("/api/player/report", json=body_one)
    assert one.status_code == 200
    assert one.get_json()["current"]["item"]["id"] == first["id"]
    assert len(one.get_json()["queue"]) == 2

    two = client.post(
        "/api/player/report",
        json={**body_one, "client_id": "client-beta"},
    )
    assert two.status_code == 200
    after = two.get_json()
    assert after["current"]["item"]["id"] == second["id"]
    assert len(after["queue"]) == 1
    assert after["notice"]["kind"] == "error"
    assert client.post(
        "/api/player/report",
        json={"item_id": first["id"], "client_id": "client-alpha", "error_code": "x"},
    ).status_code == 400


def test_queue_full_returns_429_through_api(app_factory, fake_metadata):
    app = app_factory(MAX_QUEUE_ITEMS=1)
    register_admin = app.test_client()
    setup = register_admin.post(
        "/api/auth/setup",
        json={**DEFAULT_ADMIN},
    )
    assert setup.status_code == 201
    client = register_user_client(app, "Kasun")
    assert add(client, video_id(1)).status_code == 201
    full = add(client, video_id(2))
    assert full.status_code == 429
    assert full.get_json()["code"] == "queue_full"
    assert len(client.get("/api/state").get_json()["queue"]) == 1


def test_sse_stream_opens_with_state_snapshot(client, fake_metadata):
    item = add(client, video_id(1)).get_json()["item"]
    response = client.get(
        "/api/events?client_id=sse-test-client",
        buffered=False,
    )
    assert response.status_code == 200
    assert response.mimetype == "text/event-stream"
    assert response.headers["X-Accel-Buffering"] == "no"
    try:
        first_chunk = next(response.response)
        if isinstance(first_chunk, bytes):
            first_chunk = first_chunk.decode("utf-8")
        assert first_chunk.startswith("event: state\ndata: ")
        data = json.loads(first_chunk.split("data: ", 1)[1].strip())
        assert data["current"]["item"]["id"] == item["id"]
        assert data["queue"][0]["shared_by"] == "Tester"
        assert "chat" in data and "top_profiles" in data and "top_songs" in data
    finally:
        response.close()
    assert client.get("/api/state").get_json()["listeners"] == 1


def test_api_404_and_health(app, client):
    missing = client.get("/api/nope")
    assert missing.status_code == 404
    assert missing.is_json and missing.get_json()["code"] == "http_error"
    health = app.test_client().get("/api/health").get_json()
    assert health["status"] == "ok"
    assert health["queue_items"] == 0
    assert health["scheduler_running"] is False


from conftest import ms  # noqa: E402  (shared clock helper used by reset tests)
