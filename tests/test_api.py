from __future__ import annotations

import json

from conftest import ms


def video_id(n: int) -> str:
    return f"apivid{n:05d}"[:11]


def payload(name, vid):
    return {"name": name, "url": f"https://www.youtube.com/watch?v={vid}"}


def test_home_page_has_brand_and_boot_state(client):
    response = client.get("/")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Boys House Party" in html
    assert "window.__BHP_BOOT__" in html
    assert "Tap to listen live" in html
    assert 'id="add-form"' in html
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_state_heartbeat_tracks_listeners(client, clock):
    response = client.get("/api/state")
    assert response.status_code == 200
    body = response.get_json()
    assert body["queue"] == [] and body["current"] is None
    assert body["server_time_ms"] == clock.now_ms
    assert body["reset_hour"] == 6 and body["timezone"] == "Asia/Colombo"

    first = client.post("/api/state", json={"client_id": "browser-alpha"})
    assert first.get_json()["listeners"] == 1
    both = client.post("/api/state", json={"client_id": "browser-beta"})
    assert both.get_json()["listeners"] == 2
    again = client.post("/api/state", json={"client_id": "browser-alpha"})
    assert again.get_json()["listeners"] == 2
    invalid = client.post("/api/state", json={"client_id": "bad id"})
    assert invalid.status_code == 200
    assert invalid.get_json()["listeners"] == 2


def test_add_song_flow_and_server_clock(client, clock, fake_metadata):
    response = client.post("/api/queue", json=payload("Kasun", video_id(1)))
    assert response.status_code == 201
    body = response.get_json()
    item = body["item"]
    state = body["state"]
    assert item["title"] == f"Test song {video_id(1)}"
    assert item["channel"] == "Test Channel"
    assert item["shared_by"] == "Kasun"
    assert item["duration_seconds"] == 10
    assert item["url"] == f"https://www.youtube.com/watch?v={video_id(1)}"
    assert state["current"]["item"]["id"] == item["id"]
    assert state["current"]["starts_at_ms"] == clock.now_ms + 1800
    assert state["current"]["ends_at_ms"] == clock.now_ms + 1800 + 10_000
    assert len(state["queue"]) == 1
    assert client.get("/api/state").get_json()["current"]["item"]["shared_by"] == "Kasun"

    second = client.post("/api/queue", json=payload("Nimal", video_id(2)))
    assert second.status_code == 201
    second_state = second.get_json()["state"]
    assert len(second_state["queue"]) == 2
    assert second_state["queue"][1]["shared_by"] == "Nimal"
    assert second_state["revision"] > state["revision"]
    assert second_state["current"]["item"]["id"] == item["id"]


def test_add_song_accepts_share_links_and_unicode_names(client, fake_metadata):
    for index, (name, url) in enumerate(
        [
            ("කසුන්", f"https://youtu.be/{video_id(1)}?si=abc"),
            ("Nimal Perera", f"https://www.youtube.com/shorts/{video_id(2)}"),
        ]
    ):
        response = client.post("/api/queue", json={"name": name, "url": url})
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

    bad_name = client.post("/api/queue", json=payload("A", video_id(1)))
    assert bad_name.status_code == 400
    assert bad_name.get_json()["field"] == "name"
    assert fake_metadata.calls == []

    bad_url = client.post("/api/queue", json={"name": "Kasun", "url": "https://vimeo.com/1"})
    assert bad_url.status_code == 400
    assert bad_url.get_json()["field"] == "url"
    assert fake_metadata.calls == []

    assert client.post("/api/queue", json=payload("Kasun", video_id(1))).status_code == 201
    duplicate = client.post("/api/queue", json=payload("Nimal", video_id(1)))
    assert duplicate.status_code == 409
    assert duplicate.get_json()["code"] == "duplicate"
    assert len(fake_metadata.calls) == 1


def test_metadata_failures_return_helpful_statuses(client, fake_metadata):
    fake_metadata.unavailable.add(video_id(1))
    unavailable = client.post("/api/queue", json=payload("Kasun", video_id(1)))
    assert unavailable.status_code == 503
    assert unavailable.get_json()["code"] == "metadata_unavailable"
    assert unavailable.get_json()["field"] == "url"

    fake_metadata.unavailable.clear()
    fake_metadata.rejected.add(video_id(2))
    rejected = client.post("/api/queue", json=payload("Kasun", video_id(2)))
    assert rejected.status_code == 422
    assert rejected.get_json()["code"] == "video_unavailable"
    assert client.get("/api/state").get_json()["queue"] == []


def test_auto_advance_and_loop_through_api(client, clock, fake_metadata):
    first = client.post("/api/queue", json=payload("Kasun", video_id(1))).get_json()["item"]
    second = client.post("/api/queue", json=payload("Nimal", video_id(2))).get_json()["item"]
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


def test_there_is_no_skip_or_delete_endpoint(client, fake_metadata):
    item = client.post("/api/queue", json=payload("Kasun", video_id(1))).get_json()["item"]
    assert client.post("/api/skip").status_code == 404
    assert client.delete(f"/api/queue/{item['id']}").status_code == 404
    assert client.patch("/api/state", json={}).status_code == 405
    assert client.post("/api/skip").get_json()["code"] == "http_error"
    assert len(client.get("/api/state").get_json()["queue"]) == 1


def test_daily_six_am_reset_through_api(client, clock, fake_metadata):
    first = client.post("/api/queue", json=payload("Kasun", video_id(1))).get_json()["item"]
    clock.set(ms("2026-12-17T05:59:59+05:30"))
    before = client.get("/api/state").get_json()
    assert len(before["queue"]) == 1 and before["current"]["item"]["id"] == first["id"]

    clock.set(ms("2026-12-17T06:00:00+05:30"))
    after = client.get("/api/state").get_json()
    assert after["queue"] == [] and after["current"] is None
    assert after["notice"]["kind"] == "success"
    assert after["next_reset_at_ms"] == ms("2026-12-18T06:00:00+05:30")

    new_item = client.post("/api/queue", json=payload("Nimal", video_id(2))).get_json()["item"]
    assert new_item["id"] > first["id"]
    assert client.get("/api/state").get_json()["current"]["item"]["id"] == new_item["id"]


def test_player_error_api_requires_two_clients_by_default(client, clock, fake_metadata):
    fake_metadata.durations[video_id(1)] = 60
    fake_metadata.durations[video_id(2)] = 60
    first = client.post("/api/queue", json=payload("Kasun", video_id(1))).get_json()["item"]
    second = client.post("/api/queue", json=payload("Nimal", video_id(2))).get_json()["item"]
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
    client = app.test_client()
    assert client.post("/api/queue", json=payload("Kasun", video_id(1))).status_code == 201
    full = client.post("/api/queue", json=payload("Nimal", video_id(2)))
    assert full.status_code == 429
    assert full.get_json()["code"] == "queue_full"
    assert len(client.get("/api/state").get_json()["queue"]) == 1


def test_sse_stream_opens_with_state_snapshot(client, fake_metadata):
    item = client.post("/api/queue", json=payload("Kasun", video_id(1))).get_json()["item"]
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
        assert data["queue"][0]["shared_by"] == "Kasun"
    finally:
        response.close()
    # The stream connection just identified itself as a listener.
    assert client.get("/api/state").get_json()["listeners"] == 1


def test_api_404_and_health(client, app):
    missing = client.get("/api/nope")
    assert missing.status_code == 404
    assert missing.is_json and missing.get_json()["code"] == "http_error"
    health = client.get("/api/health").get_json()
    assert health["status"] == "ok"
    assert health["queue_items"] == 0
    assert health["scheduler_running"] is False
