"""HTTP routes: the page, its JSON API, and a health check."""

from __future__ import annotations

import json
import time

from flask import (
    Blueprint,
    Response,
    current_app,
    g,
    jsonify,
    render_template,
    request,
)

from .auth import admin_required, login_required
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
    radio = _radio()
    if g.get("user") is None:
        return render_template(
            "auth.html", boot={"setup_required": radio.setup_required()}
        )
    snapshot = radio.state(viewer_id=g.user["id"])
    boot = {"state": snapshot, "user": g.user}
    return render_template("index.html", boot=boot)


@bp.route("/api/state", methods=["GET", "POST"])
@login_required
def api_state():
    client_id = None
    if request.method == "POST":
        data = _json_body()
        client_id = data.get("client_id")
    return jsonify(
        _radio().state(client_id=client_id, viewer_id=g.user["id"])
    )


@bp.get("/api/events")
@login_required
def api_events():
    """Server-sent state snapshots.

    The stream is the primary sync channel. A small snapshot is emitted when
    the revision changes, when a track's scheduled start arrives, and every
    few seconds as a clock/presence heartbeat. That keeps background tabs in
    time even when browsers throttle their JavaScript timers.
    """

    radio = _radio()
    viewer_id = int(g.user["id"])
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
                snapshot = radio.state(
                    client_id=client_id if touch_presence else None,
                    viewer_id=viewer_id,
                )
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
                    snapshot = radio.state(viewer_id=viewer_id)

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
@login_required
def api_add_to_queue():
    data = _json_body()
    result = _radio().add_track(
        g.user["id"],
        data.get("url"),
        ip=request.remote_addr or "unknown",
    )
    return jsonify(result), 201


@bp.post("/api/songs/<youtube_id>/like")
@login_required
def api_toggle_like(youtube_id):
    return jsonify(_radio().toggle_song_like(g.user["id"], youtube_id))


@bp.post("/api/chat")
@login_required
def api_chat():
    data = _json_body()
    return jsonify(_radio().send_chat(g.user["id"], data.get("body")))


@bp.post("/api/admin/skip")
@admin_required
def api_admin_skip():
    return jsonify(_radio().admin_skip_current(g.user["id"]))


@bp.post("/api/admin/clear")
@admin_required
def api_admin_clear():
    return jsonify(_radio().admin_clear_queue(g.user["id"]))


@bp.delete("/api/admin/queue/<int:item_id>")
@admin_required
def api_admin_delete(item_id):
    return jsonify(_radio().admin_delete_item(g.user["id"], item_id))


@bp.post("/api/player/report")
@login_required
def api_player_report():
    data = _json_body()
    snapshot = _radio().report_player_error(
        data.get("item_id"),
        data.get("client_id"),
        data.get("error_code"),
        viewer_id=g.user["id"],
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
