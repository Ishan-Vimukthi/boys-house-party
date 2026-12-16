from __future__ import annotations

import itertools
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import boys_house_party.radio as radio_module
from boys_house_party import create_app
from boys_house_party.youtube import (
    MetadataUnavailable,
    VideoMetadata,
    VideoRejected,
    make_thumbnail_url,
)


def ms(iso: str) -> int:
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


class FakeClock:
    def __init__(self, now_ms: int) -> None:
        self.now_ms = int(now_ms)

    def __call__(self) -> int:
        return self.now_ms

    def advance(self, milliseconds: int) -> int:
        self.now_ms += int(milliseconds)
        return self.now_ms

    def set(self, new_now_ms: int) -> int:
        self.now_ms = int(new_now_ms)
        return self.now_ms


class FakeMetadataService:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.durations: dict[str, int] = {}
        self.titles: dict[str, str] = {}
        self.rejected: set[str] = set()
        self.unavailable: set[str] = set()

    def __call__(self, video_id: str, timeout: float = 5.0) -> VideoMetadata:
        self.calls.append(video_id)
        if video_id in self.unavailable:
            raise MetadataUnavailable("YouTube didn't share that video's details just now.")
        if video_id in self.rejected:
            raise VideoRejected("That video isn't available to play here.")
        return VideoMetadata(
            video_id=video_id,
            title=self.titles.get(video_id, f"Test song {video_id}"),
            channel="Test Channel",
            duration_seconds=self.durations.get(video_id, 10),
            thumbnail_url=make_thumbnail_url(video_id),
        )


@pytest.fixture
def clock():
    return FakeClock(ms("2026-12-16T10:00:00+05:30"))


@pytest.fixture
def fake_metadata(monkeypatch):
    fake = FakeMetadataService()
    monkeypatch.setattr(radio_module, "fetch_youtube_metadata", fake)
    return fake


@pytest.fixture
def app_factory(tmp_path, clock, fake_metadata):
    counter = itertools.count(1)

    def factory(**overrides):
        db_path = tmp_path / f"boys-house-party-{next(counter)}.sqlite3"
        config = {
            "TESTING": True,
            "START_SCHEDULER": False,
            "DATABASE_PATH": str(db_path),
            "QUEUE_TIMEZONE": "Asia/Colombo",
            "QUEUE_RESET_HOUR": 6,
            "TRACK_START_DELAY_MS": 1800,
            "LISTENER_TIMEOUT_SECONDS": 15,
            "MAX_QUEUE_ITEMS": 100,
            "ADDS_PER_MINUTE": 25,
            "MAX_TRACK_SECONDS": 6 * 60 * 60,
            "ERROR_SKIP_REPORTS": 2,
            "ERROR_SKIP_GRACE_MS": 8000,
        }
        config.update(overrides)
        return create_app(config, clock=clock)

    return factory


@pytest.fixture
def app(app_factory):
    return app_factory()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def radio(app):
    return app.extensions["radio"]
