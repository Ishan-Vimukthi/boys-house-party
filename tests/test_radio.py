from __future__ import annotations

from zoneinfo import ZoneInfo

import pytest

from boys_house_party import create_app
from boys_house_party.radio import (
    RadioError,
    latest_reset_boundary_ms,
    next_reset_ms,
)

from conftest import FakeClock, ms


TZ = ZoneInfo("Asia/Colombo")
_users_by_name: dict[tuple[str, str], int] = {}


def ensure_user(service, name):
    key = (service.database_path, name)
    if key not in _users_by_name:
        if service.setup_required():
            service.setup_admin("host", "Host", "AdminPass123!")
        member_number = (
            sum(1 for path, _ in _users_by_name if path == service.database_path) + 1
        )
        user = service.register_user(name, f"member{member_number}", "UserPass123!")
        _users_by_name[key] = user["id"]
    return _users_by_name[key]


def add(service, name, video_id, *, at=None, ip=None):
    return service.add_track(
        ensure_user(service, name),
        f"https://www.youtube.com/watch?v={video_id}",
        ip=ip or f"10.0.0.{abs(hash(name)) % 200}",
        now_ms=at,
    )


def video_id(n: int) -> str:
    return f"vid{n:08d}"[:11]


def test_reset_boundaries_use_colombo_time():
    before_six = ms("2026-12-17T05:59:59+05:30")
    exactly_six = ms("2026-12-17T06:00:00+05:30")
    after_six = ms("2026-12-17T06:00:01+05:30")

    assert latest_reset_boundary_ms(before_six, TZ, 6) == ms("2026-12-16T06:00:00+05:30")
    assert next_reset_ms(before_six, TZ, 6) == exactly_six
    assert latest_reset_boundary_ms(exactly_six, TZ, 6) == exactly_six
    assert next_reset_ms(exactly_six, TZ, 6) == ms("2026-12-18T06:00:00+05:30")
    assert latest_reset_boundary_ms(after_six, TZ, 6) == exactly_six
    assert next_reset_ms(after_six, TZ, 6) == ms("2026-12-18T06:00:00+05:30")


def test_new_room_starts_idle_with_a_reset_deadline(radio, clock):
    snap = radio.state()
    assert snap["queue"] == []
    assert snap["current"] is None
    assert snap["next_reset_at_ms"] == ms("2026-12-17T06:00:00+05:30")
    assert snap["next_reset_at_ms"] > clock.now_ms
    assert snap["reset_hour"] == 6
    assert snap["timezone"] == "Asia/Colombo"
    assert snap["notice"] is None


def test_queue_loops_in_order_and_only_after_a_song_finishes(radio, clock, fake_metadata):
    fake_metadata.durations[video_id(1)] = 10
    fake_metadata.durations[video_id(2)] = 20
    service = radio
    first = add(service, "Kasun", video_id(1))
    second = add(service, "Nimal", video_id(2))
    first_id = first["item"]["id"]
    second_id = second["item"]["id"]
    snap = service.state()
    assert snap["current"]["item"]["id"] == first_id
    assert snap["current"]["starts_at_ms"] == clock.now_ms + 1800
    assert second["item"]["shared_by"] == "Nimal"

    starts = snap["current"]["starts_at_ms"]
    clock.set(starts + 10_000 - 1)
    assert service.tick() is False
    assert service.state()["current"]["item"]["id"] == first_id

    clock.set(starts + 10_000)
    assert service.tick() is True
    snap = service.state()
    assert snap["current"]["item"]["id"] == second_id
    assert snap["current"]["starts_at_ms"] == clock.now_ms + 1800

    clock.set(snap["current"]["starts_at_ms"] + 20_000)
    assert service.tick() is True
    snap = service.state()
    assert snap["current"]["item"]["id"] == first_id
    assert snap["current"]["starts_at_ms"] == clock.now_ms + 1800
    assert [item["id"] for item in snap["queue"]] == [first_id, second_id]


def test_single_item_queue_also_loops(radio, clock, fake_metadata):
    fake_metadata.durations[video_id(3)] = 7
    result = add(radio, "Kasun", video_id(3))
    item_id = result["item"]["id"]
    snap = radio.state()
    first_cycle = snap["current"]["starts_at_ms"]

    clock.set(first_cycle + 7000)
    assert radio.tick() is True
    snap = radio.state()
    assert snap["current"]["item"]["id"] == item_id
    assert snap["current"]["starts_at_ms"] == clock.now_ms + 1800
    assert snap["current"]["starts_at_ms"] > first_cycle


def test_revision_changes_when_appending_to_an_active_queue(radio, fake_metadata):
    add(radio, "Kasun", video_id(1))
    revision_after_first = radio.state()["revision"]
    add(radio, "Nimal", video_id(2))
    snap = radio.state()
    assert len(snap["queue"]) == 2
    assert snap["revision"] > revision_after_first
    assert snap["current"]["item"]["id"] == snap["queue"][0]["id"]


def test_midnight_is_not_reset_only_six_am_is(radio, clock, fake_metadata):
    add(radio, "Kasun", video_id(1))
    clock.set(ms("2026-12-17T00:00:01+05:30"))
    snap = radio.state()
    assert len(snap["queue"]) == 1
    assert snap["next_reset_at_ms"] == ms("2026-12-17T06:00:00+05:30")


def test_six_am_reset_clears_queue_and_announces_a_fresh_day(radio, clock, fake_metadata):
    first = add(radio, "Kasun", video_id(1))
    old_id = first["item"]["id"]

    clock.set(ms("2026-12-17T05:59:59+05:30"))
    snap = radio.state()
    assert [item["id"] for item in snap["queue"]] == [old_id]

    clock.set(ms("2026-12-17T06:00:00+05:30"))
    snap = radio.state()
    assert snap["queue"] == []
    assert snap["current"] is None
    assert snap["notice"]["kind"] == "success"
    assert "Fresh queue" in snap["notice"]["text"]
    assert snap["next_reset_at_ms"] == ms("2026-12-18T06:00:00+05:30")

    fresh = add(radio, "Nimal", video_id(2))
    assert fresh["item"]["id"] > old_id
    assert fresh["state"]["current"]["item"]["id"] == fresh["item"]["id"]


def test_reset_catches_up_after_service_was_offline_for_days(radio, clock, fake_metadata):
    add(radio, "Kasun", video_id(1))
    clock.set(ms("2026-12-20T09:15:00+05:30"))
    snap = radio.state()
    assert snap["queue"] == []
    assert snap["current"] is None
    assert snap["next_reset_at_ms"] == ms("2026-12-21T06:00:00+05:30")


def test_existing_queue_survives_a_service_restart(tmp_path, clock, fake_metadata):
    config = {
        "TESTING": True,
        "START_SCHEDULER": False,
        "DATABASE_PATH": str(tmp_path / "persistent.sqlite3"),
        "QUEUE_TIMEZONE": "Asia/Colombo",
        "TRACK_START_DELAY_MS": 1800,
    }
    first_app = create_app(config, clock=clock)
    first_service = first_app.extensions["radio"]
    fake_metadata.durations[video_id(1)] = 10
    add(first_service, "Kasun", video_id(1))
    before = first_service.state()

    clock.advance(5000)
    second_app = create_app(config, clock=clock)
    snap = second_app.extensions["radio"].state()
    assert len(snap["queue"]) == 1
    assert snap["current"]["item"]["id"] == before["queue"][0]["id"]
    assert snap["current"]["starts_at_ms"] == before["current"]["starts_at_ms"]


def test_presence_counts_unique_clients_and_expires_old_ones(radio, clock):
    radio.state(client_id="client-alpha")
    assert radio.state()["listeners"] == 1
    radio.state(client_id="client-alpha")
    radio.state(client_id="client-beta")
    assert radio.state()["listeners"] == 2
    clock.advance(5000)
    radio.state(client_id="client-gamma")
    assert radio.state()["listeners"] == 3
    clock.advance(11_000)
    snap = radio.state(client_id="client-gamma")
    assert snap["listeners"] == 1
    assert radio.state(client_id="bad id")["listeners"] == 1


def test_names_are_cleaned_and_validated(radio):
    assert radio.clean_name("  Kasun   Perera  ") == "Kasun Perera"
    assert radio.clean_name("  කසුන්\u200b  ") == "කසුන්"
    with pytest.raises(RadioError) as short:
        radio.clean_name(" A ")
    assert short.value.field == "name" and short.value.status == 400
    with pytest.raises(RadioError):
        radio.clean_name("x" * 33)
    with pytest.raises(RadioError):
        radio.clean_name(None)


def test_duplicate_and_queue_limit_are_rejected(radio, app_factory, fake_metadata):
    add(radio, "Kasun", video_id(1))
    with pytest.raises(RadioError) as duplicate:
        add(radio, "Nimal", video_id(1))
    assert duplicate.value.status == 409 and duplicate.value.code == "duplicate"
    assert len(fake_metadata.calls) == 1

    full_app = app_factory(MAX_QUEUE_ITEMS=2)
    full = full_app.extensions["radio"]
    add(full, "Kasun", video_id(1))
    add(full, "Nimal", video_id(2))
    with pytest.raises(RadioError) as queue_full:
        add(full, "Tharindu", video_id(3))
    assert queue_full.value.status == 429 and queue_full.value.code == "queue_full"


def test_rate_limit_is_per_ip_and_recovers_after_a_minute(app_factory, clock):
    limited_app = app_factory(ADDS_PER_MINUTE=2)
    limited = limited_app.extensions["radio"]
    same_ip = "203.0.113.5"
    add(limited, "Kasun", video_id(1), ip=same_ip)
    add(limited, "Nimal", video_id(2), ip=same_ip)
    with pytest.raises(RadioError) as limited_error:
        add(limited, "Tharindu", video_id(3), ip=same_ip)
    assert limited_error.value.status == 429
    assert limited_error.value.code == "rate_limited"
    clock.advance(61_000)
    result = add(limited, "Tharindu", video_id(3), ip=same_ip)
    assert result["item"]["youtube_id"] == video_id(3)


def test_long_video_is_rejected_before_it_can_enter_queue(app_factory, fake_metadata):
    short_app = app_factory(MAX_TRACK_SECONDS=60)
    service = short_app.extensions["radio"]
    fake_metadata.durations[video_id(1)] = 61
    with pytest.raises(RadioError) as too_long:
        add(service, "Kasun", video_id(1))
    assert too_long.value.status == 422 and too_long.value.code == "too_long"
    assert service.state()["queue"] == []


def test_unavailable_metadata_does_not_add_anything(radio, fake_metadata):
    fake_metadata.unavailable.add(video_id(1))
    with pytest.raises(RadioError) as unavailable:
        add(radio, "Kasun", video_id(1))
    assert unavailable.value.status == 503
    assert unavailable.value.field == "url"
    fake_metadata.unavailable.clear()
    fake_metadata.rejected.add(video_id(2))
    with pytest.raises(RadioError) as rejected:
        add(radio, "Kasun", video_id(2))
    assert rejected.value.status == 422
    assert radio.state()["queue"] == []


def test_unplayable_song_is_retired_after_two_client_errors(radio, clock, fake_metadata):
    fake_metadata.durations[video_id(1)] = 60
    fake_metadata.durations[video_id(2)] = 60
    fake_metadata.durations[video_id(3)] = 60
    first = add(radio, "Kasun", video_id(1))["item"]
    add(radio, "Nimal", video_id(2))
    add(radio, "Tharindu", video_id(3))
    clock.advance(1800 + 2000)

    radio.report_player_error(first["id"], "client-alpha", 150)
    snap = radio.state()
    assert snap["current"]["item"]["id"] == first["id"]
    assert len(snap["queue"]) == 3
    assert snap["notice"] is None

    snap = radio.report_player_error(first["id"], "client-beta", 150)
    assert snap["current"]["item"]["id"] != first["id"]
    assert all(item["id"] != first["id"] for item in snap["queue"])
    assert len(snap["queue"]) == 2
    assert snap["notice"]["kind"] == "error"
    assert first["title"] in snap["notice"]["text"]
    assert snap["notice"]["id"] > 0


def test_single_listener_error_waits_for_grace_before_retiring(radio, clock, fake_metadata):
    fake_metadata.durations[video_id(1)] = 60
    fake_metadata.durations[video_id(2)] = 60
    first = add(radio, "Kasun", video_id(1))["item"]
    add(radio, "Nimal", video_id(2))
    start = radio.state()["current"]["starts_at_ms"]
    clock.set(start + 1000)
    radio.report_player_error(first["id"], "client-alpha", 150)
    clock.set(start + 7999)
    assert radio.state()["current"]["item"]["id"] == first["id"]
    clock.set(start + 8000)
    snap = radio.state()
    assert snap["current"]["item"]["id"] != first["id"]
    assert all(item["id"] != first["id"] for item in snap["queue"])
    assert snap["notice"]["kind"] == "error"


def test_error_reports_for_non_current_or_invalid_items_are_ignored(radio, clock, fake_metadata):
    first = add(radio, "Kasun", video_id(1))["item"]
    second = add(radio, "Nimal", video_id(2))["item"]
    radio.report_player_error(second["id"], "client-alpha", 150)
    radio.report_player_error(second["id"], "client-beta", 150)
    snap = radio.state()
    assert snap["current"]["item"]["id"] == first["id"]
    assert len(snap["queue"]) == 2
    with pytest.raises(RadioError):
        radio.report_player_error(first["id"], "no", 150)
    with pytest.raises(RadioError):
        radio.report_player_error(first["id"], "client-alpha", "not-a-code")
    with pytest.raises(RadioError):
        radio.report_player_error("bad", "client-alpha", 150)
