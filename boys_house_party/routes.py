"""HTTP routes: the page, its JSON API, and a health check."""

from __future__ import annotations

import json
import time

from flask import Blueprint, Response, current_app, jsonify, render_template, request

from .radio import RadioError


bp = Blueprint("main", __name__)


def _radio():
    return current_app.extensions["radio"]


def _json_body() -> dict:
    if not request.is_json:
        raise RadioError(
            "Send a JSON body with Content-Type: application/json.",
            status=415,
            code="unsupported_media_type",
        )
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise RadioError("Send a valid JSON object.", code="invalid_json")
    return data


@bp.get("/")
def index():
    snapshot = _radio().state()
    boot = {"state": snapshot}
    return render_template("index.html", boot=boot)


@bp.route("/api/state", methods=["GET", "POST"])
def api_state():
    client_id = None
    if request.method == "POST":
        data = _json_body()
        client_id = data.get("client_id")
    return jsonify(_radio().state(client_id=client_id))


@bp.get("/api/events")
def api_events():
    """Server-sent state snapshots.

    The stream is the primary sync channel. A small snapshot is emitted when
    the revision changes, when a track's scheduled start arrives, and every
    few seconds as a clock/presence heartbeat. That keeps background tabs in
    time even when browsers throttle their JavaScript timers.
    """

    radio = _radio()
    client_id = request.args.get("client_id")
    if not isinstance(client_id, str) or not client_id:
        client_id = None

    def event_stream():
        last_revision: int | None = None
        last_presence_at = 0
        last_sent_at = 0
        announced_start_item: int | None = None
        snapshot = None

        while True:
            now = radio.now_ms()
            revision = radio.revision()
            touch_presence = last_presence_at == 0 or now - last_presence_at >= 4000

            if last_revision is None or revision != last_revision or touch_presence:
                snapshot = radio.state(client_id=client_id if touch_presence else None)
                if touch_presence:
                    last_presence_at = now
            else:
                timing = radio.current_timing()
                if (
                    timing is not None
                    and timing["item_id"] != announced_start_item
                    and now >= timing["starts_at_ms"]
                    and now < timing["ends_at_ms"]
                ):
                    # A second, timer-independent nudge at the exact start.
                    snapshot = radio.state()

            if snapshot is not None:
                payload = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":"))
                yield f"event: state\ndata: {payload}\n\n"
                last_revision = int(snapshot["revision"])
                last_sent_at = now
                current = snapshot.get("current")
                if current is not None and now >= current["starts_at_ms"]:
                    announced_start_item = int(current["item"]["id"])
                snapshot = None
            elif now - last_sent_at >= 10_000:
                yield ": keep-alive\n\n"
                last_sent_at = now

            time.sleep(0.3)

    response = Response(event_stream(), mimetype="text/event-stream")
    response.headers["Cache-Control"] = "no-cache, no-transform"
    response.headers["X-Accel-Buffering"] = "no"
    return response


@bp.post("/api/queue")
def api_add_to_queue():
    data = _json_body()
    result = _radio().add_track(
        data.get("name"),
        data.get("url"),
        ip=request.remote_addr or "unknown",
    )
    return jsonify(result), 201


@bp.post("/api/player/report")
def api_player_report():
    data = _json_body()
    snapshot = _radio().report_player_error(
        data.get("item_id"),
        data.get("client_id"),
        data.get("error_code"),
    )
    return jsonify(snapshot)


@bp.get("/api/health")
def api_health():
    snapshot = _radio().state()
    scheduler = current_app.extensions.get("scheduler")
    return jsonify(
        {
            "status": "ok",
            "server_time_ms": snapshot["server_time_ms"],
            "queue_items": len(snapshot["queue"]),
            "scheduler_running": bool(scheduler and scheduler.is_running()),
        }
    )
