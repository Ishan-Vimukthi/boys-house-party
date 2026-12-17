"""YouTube link parsing and best-effort metadata lookup (no API key needed)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass


YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
ALLOWED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "www.youtu.be",
    "youtube-nocookie.com",
    "www.youtube-nocookie.com",
}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

# The public web-player key and client version used by youtube.com itself.
# These are not secrets. Metadata is still best-effort and has an oEmbed check.
INNERTUBE_KEY = "AIzaSyAO_FJ2SlqU8Q4STEHLGCilw_Y9_11qcW8"
INNERTUBE_CLIENT_VERSION = "2.20261216.00.00"
ANDROID_CLIENT_VERSION = "20.10.38"
ANDROID_USER_AGENT = (
    "com.google.android.youtube/20.10.38 (Linux; U; Android 14) gzip"
)
INNERTUBE_URL = (
    "https://www.youtube.com/youtubei/v1/player"
    f"?prettyPrint=false&key={INNERTUBE_KEY}"
)


class VideoRejected(Exception):
    """The video exists in the URL but cannot be played in this room."""


class MetadataUnavailable(Exception):
    """YouTube could not be reached, so the caller can try again."""


@dataclass(frozen=True)
class VideoMetadata:
    video_id: str
    title: str
    channel: str
    duration_seconds: int
    thumbnail_url: str


@dataclass(frozen=True)
class LookupResult:
    kind: str  # "ok" | "rejected" | "error"
    title: str = ""
    channel: str = ""
    duration_seconds: int | None = None
    thumbnail_url: str = ""
    detail: str = ""


def parse_youtube_url(raw) -> str:
    """Return a validated 11-character video id, or raise ``ValueError``."""

    if not isinstance(raw, str):
        raise ValueError("Paste a YouTube link.")
    text = raw.strip()
    if not text:
        raise ValueError("Paste a YouTube link.")
    if len(text) > 2048:
        raise ValueError("That link is too long.")
    if "://" not in text:
        text = "https://" + text

    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError("Only regular YouTube links are supported.")
    host = (parsed.hostname or "").lower().rstrip(".")
    if host not in ALLOWED_HOSTS:
        raise ValueError("Only YouTube links are supported.")

    path = parsed.path or "/"
    candidate = ""
    if host in {"youtu.be", "www.youtu.be"}:
        segments = [segment for segment in path.split("/") if segment]
        candidate = segments[0] if len(segments) == 1 else ""
    elif path.rstrip("/") == "/watch":
        values = urllib.parse.parse_qs(parsed.query).get("v") or []
        candidate = values[0] if values else ""
    else:
        for prefix in ("/shorts/", "/embed/", "/live/", "/v/"):
            if path.startswith(prefix):
                remainder = path[len(prefix) :].strip("/")
                candidate = remainder if "/" not in remainder else ""
                break

    candidate = candidate.strip()
    if not YOUTUBE_ID_RE.fullmatch(candidate):
        raise ValueError(
            "That doesn't look like a single YouTube video link. "
            "Copy the link from the video's Watch or Share button."
        )
    return candidate


def _meta_text(value, fallback: str, limit: int) -> str:
    if not isinstance(value, str):
        return fallback
    printable = "".join(ch if ch >= " " and ch != "\x7f" else " " for ch in value)
    value = " ".join(printable.split()).strip()
    if not value:
        return fallback
    return value[:limit].rstrip()


def make_thumbnail_url(video_id: str) -> str:
    # This static frame is available for every public video. When YouTube
    # supplies a richer thumbnail through the metadata lookup we use it instead.
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _pick_thumbnail(details: dict, video_id: str) -> str:
    thumbnails = (details.get("thumbnail") or {}).get("thumbnails") or []
    best = ""
    best_width = -1
    for thumbnail in thumbnails:
        if not isinstance(thumbnail, dict):
            continue
        url = thumbnail.get("url")
        if not isinstance(url, str):
            continue
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or not (
            (parsed.hostname or "").endswith(".ytimg.com")
            or parsed.hostname in {"ytimg.com", "img.youtube.com"}
        ):
            continue
        try:
            width = int(thumbnail.get("width") or 0)
        except (TypeError, ValueError):
            width = 0
        if width > best_width:
            best_width = width
            best = url
    return best or make_thumbnail_url(video_id)


def _request_json(
    url: str,
    *,
    timeout: float,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> dict:
    request_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, data=data, headers=request_headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2_000_000).decode("utf-8", "replace")
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("Unexpected metadata response")
    return parsed


def _lookup_result_from_player(data: dict, video_id: str) -> LookupResult:
    details = data.get("videoDetails")
    playability = data.get("playabilityStatus") or {}
    if isinstance(details, dict) and details.get("videoId") == video_id:
        if details.get("isLiveContent") is True:
            return LookupResult(
                kind="rejected",
                detail="Live streams can't join the queue. Use a regular uploaded video.",
            )
        try:
            duration = int(details.get("lengthSeconds") or 0)
        except (TypeError, ValueError):
            duration = 0
        if duration <= 0:
            return LookupResult(
                kind="error", detail="YouTube did not report a usable duration."
            )
        return LookupResult(
            kind="ok",
            title=_meta_text(details.get("title"), "Untitled YouTube video", 180),
            channel=_meta_text(details.get("author"), "YouTube", 80),
            duration_seconds=duration,
            thumbnail_url=_pick_thumbnail(details, video_id),
        )

    status = str(playability.get("status") or "").upper()
    if status in {"ERROR", "LOGIN_REQUIRED", "AGE_CHECK_REQUIRED"}:
        return LookupResult(
            kind="rejected",
            detail=(
                "That video isn't available to play here. "
                "Try a public, embeddable video."
            ),
        )
    return LookupResult(kind="error", detail="YouTube returned no video details.")


def _lookup_innertube(video_id: str, timeout: float) -> LookupResult:
    payload = json.dumps(
        {
            "context": {
                "client": {
                    "clientName": "WEB",
                    "clientVersion": INNERTUBE_CLIENT_VERSION,
                    "hl": "en",
                }
            },
            "videoId": video_id,
        }
    ).encode("utf-8")
    try:
        data = _request_json(INNERTUBE_URL, timeout=timeout, data=payload)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return LookupResult(kind="error", detail="inner-tube request failed")
    return _lookup_result_from_player(data, video_id)


def _lookup_innertube_android(video_id: str, timeout: float) -> LookupResult:
    """A second client often succeeds when YouTube throttles the web client."""

    payload = json.dumps(
        {
            "context": {
                "client": {
                    "clientName": "ANDROID",
                    "clientVersion": ANDROID_CLIENT_VERSION,
                    "androidSdkVersion": 34,
                    "hl": "en",
                }
            },
            "videoId": video_id,
        }
    ).encode("utf-8")
    headers = {
        "User-Agent": ANDROID_USER_AGENT,
        "X-YouTube-Client-Name": "3",
        "X-YouTube-Client-Version": ANDROID_CLIENT_VERSION,
    }
    try:
        data = _request_json(
            INNERTUBE_URL, timeout=timeout, data=payload, headers=headers
        )
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return LookupResult(kind="error", detail="android inner-tube request failed")
    return _lookup_result_from_player(data, video_id)


def _parse_watch_page(html: str, video_id: str) -> LookupResult:
    """Read the player response embedded in a regular YouTube watch page."""

    if not isinstance(html, str) or not html:
        return LookupResult(kind="error", detail="empty watch page")
    marker = re.search(r"ytInitialPlayerResponse\s*=\s*", html)
    if marker is not None:
        opening = html.find("{", marker.end())
        if opening != -1:
            try:
                data, _ = json.JSONDecoder().raw_decode(html[opening:])
            except (TypeError, ValueError):
                data = None
            if isinstance(data, dict):
                return _lookup_result_from_player(data, video_id)
    return LookupResult(kind="error", detail="watch page exposed no video details")


def _lookup_watch_page(video_id: str, timeout: float) -> LookupResult:
    url = f"https://www.youtube.com/watch?v={video_id}&hl=en"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        # Avoid the EU consent interstitial, which would hide the player data.
        "Cookie": "CONSENT=YES+1; SOCS=CAI",
    }
    try:
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=timeout) as response:
            html = response.read(3_000_000).decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return LookupResult(kind="error", detail="watch page request failed")
    return _parse_watch_page(html, video_id)


def _lookup_fallback(video_id: str, timeout: float) -> LookupResult:
    """Try the watch page and the Android client when the web lookup is blocked."""

    timeout = max(0.5, float(timeout))
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="bhp-meta-fallback") as pool:
        watch_future = pool.submit(_lookup_watch_page, video_id, timeout)
        android_future = pool.submit(_lookup_innertube_android, video_id, timeout)
        results: list[LookupResult] = []
        for future in (watch_future, android_future):
            try:
                results.append(future.result(timeout=timeout + 1.0))
            except Exception:
                results.append(
                    LookupResult(kind="error", detail="fallback lookup failed")
                )
    for result in results:
        if result.kind == "ok" and result.duration_seconds:
            return result
    for result in results:
        if result.kind == "rejected":
            return result
    return LookupResult(kind="error", detail="fallback lookups returned no details")


def _lookup_oembed(video_id: str, timeout: float) -> LookupResult:
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    url = (
        "https://www.youtube.com/oembed?url="
        + urllib.parse.quote(watch_url, safe="")
        + "&format=json"
    )
    try:
        data = _request_json(url, timeout=timeout)
    except urllib.error.HTTPError as error:
        if error.code in {400, 401, 403, 404}:
            return LookupResult(
                kind="rejected",
                detail=(
                    "This video can't be embedded or isn't available. "
                    "Try a different public YouTube video."
                ),
            )
        return LookupResult(kind="error", detail="oEmbed request failed")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
        return LookupResult(kind="error", detail="oEmbed request failed")

    if not data.get("title"):
        return LookupResult(kind="rejected", detail="That link is not a playable YouTube video.")
    return LookupResult(
        kind="ok",
        title=_meta_text(data.get("title"), "Untitled YouTube video", 180),
        channel=_meta_text(data.get("author_name"), "YouTube", 80),
    )


def _metadata_from_lookup(video_id: str, result: LookupResult) -> VideoMetadata:
    return VideoMetadata(
        video_id=video_id,
        title=result.title,
        channel=result.channel,
        duration_seconds=int(result.duration_seconds),
        thumbnail_url=result.thumbnail_url or make_thumbnail_url(video_id),
    )


def fetch_youtube_metadata(video_id: str, timeout: float = 5.0) -> VideoMetadata:
    """Look up title, channel, and duration.

    Raises ``VideoRejected`` for unavailable/private/live/embed-disabled items
    and ``MetadataUnavailable`` when the lookup services cannot be reached.
    """

    timeout = max(0.5, float(timeout))
    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="bhp-meta") as pool:
        inner_future = pool.submit(_lookup_innertube, video_id, timeout)
        oembed_future = pool.submit(_lookup_oembed, video_id, timeout)
        try:
            inner = inner_future.result(timeout=timeout + 1.0)
        except Exception:
            inner = LookupResult(kind="error", detail="inner-tube lookup failed")
        try:
            oembed = oembed_future.result(timeout=timeout + 1.0)
        except Exception:
            oembed = LookupResult(kind="error", detail="oEmbed lookup failed")

    if oembed.kind == "rejected":
        raise VideoRejected(oembed.detail)
    if inner.kind == "ok" and inner.duration_seconds:
        return _metadata_from_lookup(video_id, inner)

    # YouTube sometimes rejects the web-player lookup (especially from data
    # centre IPs) even though the video is public and embeddable. Try the
    # watch page and the Android client before treating it as unavailable.
    fallback = _lookup_fallback(video_id, timeout)
    if fallback.kind == "ok" and fallback.duration_seconds:
        return _metadata_from_lookup(video_id, fallback)
    if fallback.kind == "rejected":
        raise VideoRejected(fallback.detail)
    if inner.kind == "rejected":
        raise VideoRejected(inner.detail)
    raise MetadataUnavailable(
        "YouTube didn't share that video's details just now. Please try again."
    )
