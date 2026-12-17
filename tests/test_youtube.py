from __future__ import annotations

import json

import pytest

import boys_house_party.youtube as youtube


VIDEO_ID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "http://youtube.com/watch?v=dQw4w9WgXcQ&t=42s&list=PL123",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch/?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ?si=share-token",
        "https://www.youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
        "https://www.youtube.com/embed/dQw4w9WgXcQ?autoplay=1",
        "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ",
        "https://www.youtube.com/live/dQw4w9WgXcQ",
        "https://www.youtube.com/v/dQw4w9WgXcQ",
        "youtu.be/dQw4w9WgXcQ",
        "  https://www.youtube.com/watch?v=dQw4w9WgXcQ  ",
    ],
)
def test_parse_youtube_url_accepts_video_link_forms(url):
    assert youtube.parse_youtube_url(url) == VIDEO_ID


@pytest.mark.parametrize(
    "value",
    [
        None,
        42,
        "",
        "   ",
        "https://vimeo.com/123456789",
        "https://www.youtube.com/playlist?list=PL123",
        "https://www.youtube.com/channel/UC123",
        "https://www.youtube.com/@somechannel",
        "https://www.youtube.com/watch",
        "https://www.youtube.com/watch?v=too-short",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQextra",
        "https://youtu.be/",
        "https://youtu.be/dQw4w9WgXcQ/extra",
        "https://www.youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "https://youtube.com@evil.example/watch?v=dQw4w9WgXcQ",
        "javascript:alert('dQw4w9WgXcQ')",
        "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
        "watch this https://youtu.be/dQw4w9WgXcQ please",
        "https://example.com/?next=https://youtu.be/dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&x=" + "a" * 2100,
    ],
)
def test_parse_youtube_url_rejects_non_video_or_untrusted_links(value):
    with pytest.raises(ValueError):
        youtube.parse_youtube_url(value)


def test_pick_thumbnail_uses_best_youtube_https_image():
    details = {
        "thumbnail": {
            "thumbnails": [
                {"url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg", "width": 480, "height": 360},
                {"url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.webp", "width": 1920, "height": 1080},
                {"url": "https://evil.example/vi/dQw4w9WgXcQ/huge.jpg", "width": 9999, "height": 9999},
                {"url": "http://i.ytimg.com/vi/dQw4w9WgXcQ/not-https.jpg", "width": 9999, "height": 9999},
            ]
        }
    }
    assert youtube._pick_thumbnail(details, VIDEO_ID) == (
        "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.webp"
    )


def test_pick_thumbnail_falls_back_to_static_thumbnail():
    assert youtube._pick_thumbnail({}, VIDEO_ID) == (
        "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    )
    assert youtube._pick_thumbnail(
        {"thumbnail": {"thumbnails": [{"url": "https://evil.example/x.jpg", "width": 99}]}},
        VIDEO_ID,
    ) == "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"


def _patch_lookups(monkeypatch, *, inner, oembed, fallback=None):
    monkeypatch.setattr(youtube, "_lookup_innertube", lambda video_id, timeout: inner)
    monkeypatch.setattr(youtube, "_lookup_oembed", lambda video_id, timeout: oembed)
    monkeypatch.setattr(
        youtube,
        "_lookup_fallback",
        lambda video_id, timeout: fallback
        or youtube.LookupResult(kind="error", detail="fallback skipped"),
    )


def test_fetch_metadata_returns_inner_metadata(monkeypatch):
    inner = youtube.LookupResult(
        kind="ok",
        title="A real song",
        channel="A channel",
        duration_seconds=213,
        thumbnail_url="https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.webp",
    )
    _patch_lookups(monkeypatch, inner=inner, oembed=youtube.LookupResult(kind="ok"))
    meta = youtube.fetch_youtube_metadata(VIDEO_ID, timeout=1.0)
    assert meta.title == "A real song"
    assert meta.channel == "A channel"
    assert meta.duration_seconds == 213
    assert meta.thumbnail_url.endswith("maxresdefault.webp")


def test_fetch_metadata_falls_back_to_static_thumbnail(monkeypatch):
    inner = youtube.LookupResult(
        kind="ok", title="Song", channel="Artist", duration_seconds=99
    )
    _patch_lookups(monkeypatch, inner=inner, oembed=youtube.LookupResult(kind="ok"))
    meta = youtube.fetch_youtube_metadata(VIDEO_ID, timeout=1.0)
    assert meta.thumbnail_url == f"https://i.ytimg.com/vi/{VIDEO_ID}/hqdefault.jpg"


def test_fetch_metadata_rejects_when_oembed_says_not_embeddable(monkeypatch):
    inner = youtube.LookupResult(
        kind="ok", title="Song", channel="Artist", duration_seconds=99
    )
    _patch_lookups(
        monkeypatch,
        inner=inner,
        oembed=youtube.LookupResult(kind="rejected", detail="Embedding is disabled."),
    )
    with pytest.raises(youtube.VideoRejected, match="Embedding is disabled"):
        youtube.fetch_youtube_metadata(VIDEO_ID, timeout=1.0)


def test_fetch_metadata_rejects_live_or_unavailable_video(monkeypatch):
    _patch_lookups(
        monkeypatch,
        inner=youtube.LookupResult(kind="rejected", detail="Live streams can't join the queue."),
        oembed=youtube.LookupResult(kind="ok"),
    )
    with pytest.raises(youtube.VideoRejected, match="Live streams"):
        youtube.fetch_youtube_metadata(VIDEO_ID, timeout=1.0)


def test_fetch_metadata_raises_retryable_error_without_duration(monkeypatch):
    _patch_lookups(
        monkeypatch,
        inner=youtube.LookupResult(kind="error"),
        oembed=youtube.LookupResult(kind="ok"),
    )
    with pytest.raises(youtube.MetadataUnavailable):
        youtube.fetch_youtube_metadata(VIDEO_ID, timeout=1.0)


def test_fetch_metadata_uses_fallback_when_web_lookup_is_rejected(monkeypatch):
    _patch_lookups(
        monkeypatch,
        inner=youtube.LookupResult(
            kind="rejected",
            detail="That video isn't available to play here.",
        ),
        oembed=youtube.LookupResult(kind="ok"),
        fallback=youtube.LookupResult(
            kind="ok",
            title="Fallback song",
            channel="Fallback artist",
            duration_seconds=184,
            thumbnail_url=f"https://i.ytimg.com/vi/{VIDEO_ID}/maxresdefault.webp",
        ),
    )
    meta = youtube.fetch_youtube_metadata(VIDEO_ID, timeout=1.0)
    assert meta.title == "Fallback song"
    assert meta.channel == "Fallback artist"
    assert meta.duration_seconds == 184
    assert meta.thumbnail_url.endswith("maxresdefault.webp")


def test_fetch_metadata_uses_fallback_when_web_lookup_is_unavailable(monkeypatch):
    _patch_lookups(
        monkeypatch,
        inner=youtube.LookupResult(kind="error"),
        oembed=youtube.LookupResult(kind="ok"),
        fallback=youtube.LookupResult(
            kind="ok",
            title="Fallback song",
            channel="Fallback artist",
            duration_seconds=184,
        ),
    )
    meta = youtube.fetch_youtube_metadata(VIDEO_ID, timeout=1.0)
    assert meta.title == "Fallback song"
    assert meta.thumbnail_url == f"https://i.ytimg.com/vi/{VIDEO_ID}/hqdefault.jpg"


def test_fetch_metadata_reports_fallback_rejection(monkeypatch):
    _patch_lookups(
        monkeypatch,
        inner=youtube.LookupResult(kind="error"),
        oembed=youtube.LookupResult(kind="ok"),
        fallback=youtube.LookupResult(
            kind="rejected", detail="Fallback says this is not embeddable."
        ),
    )
    with pytest.raises(youtube.VideoRejected, match="Fallback says"):
        youtube.fetch_youtube_metadata(VIDEO_ID, timeout=1.0)


def _watch_payload(**details):
    video_details = {
        "videoId": VIDEO_ID,
        "title": "Watch page song",
        "author": "Watch page channel",
        "lengthSeconds": "184",
        "isLiveContent": False,
        "thumbnail": {
            "thumbnails": [
                {
                    "url": f"https://i.ytimg.com/vi/{VIDEO_ID}/maxresdefault.webp",
                    "width": 1280,
                }
            ]
        },
    }
    video_details.update(details)
    return {
        "playabilityStatus": {"status": "LOGIN_REQUIRED"},
        "videoDetails": video_details,
    }


def test_parse_watch_page_extracts_details_even_if_login_is_required():
    html = (
        "<html><script>var ytInitialPlayerResponse = "
        + json.dumps(_watch_payload())
        + ";</script></html>"
    )
    result = youtube._parse_watch_page(html, VIDEO_ID)
    assert result.kind == "ok"
    assert result.title == "Watch page song"
    assert result.channel == "Watch page channel"
    assert result.duration_seconds == 184
    assert result.thumbnail_url.endswith("maxresdefault.webp")


def test_parse_watch_page_rejects_live_stream():
    html = (
        "var ytInitialPlayerResponse = "
        + json.dumps(_watch_payload(isLiveContent=True))
        + ";"
    )
    result = youtube._parse_watch_page(html, VIDEO_ID)
    assert result.kind == "rejected"
    assert "Live streams" in result.detail


def test_parse_watch_page_handles_missing_or_broken_data():
    assert youtube._parse_watch_page("", VIDEO_ID).kind == "error"
    assert youtube._parse_watch_page("no player data here", VIDEO_ID).kind == "error"
    broken = 'var ytInitialPlayerResponse = {"videoDetails": '
    assert youtube._parse_watch_page(broken, VIDEO_ID).kind == "error"
    wrong_id = _watch_payload(videoId="dQw4w9WgXcE")
    broken_id = "var ytInitialPlayerResponse = " + json.dumps(wrong_id) + ";"
    assert youtube._parse_watch_page(broken_id, VIDEO_ID).kind != "ok"


def test_metadata_text_is_normalised_and_bounded():
    assert youtube._meta_text("  A\x00  song\nname  ", "fallback", 180) == "A song name"
    assert youtube._meta_text("x" * 300, "fallback", 180) == "x" * 180
    assert youtube._meta_text("", "fallback", 180) == "fallback"
    assert youtube._meta_text(None, "fallback", 180) == "fallback"
