"""Account login, registration, sessions, and role checks."""

from __future__ import annotations

from functools import wraps

from flask import (
    Blueprint,
    current_app,
    g,
    jsonify,
    redirect,
    request,
    session,
)

from .radio import RadioError


auth_bp = Blueprint("auth", __name__)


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


@auth_bp.before_app_request
def load_current_user():
    g.user = None
    user_id = session.get("user_id")
    if user_id is None:
        return
    user = _radio().get_user(user_id)
    if user is None:
        session.clear()
        return
    g.user = user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            if request.path.startswith("/api/"):
                raise RadioError(
                    "Please log in to continue.",
                    status=401,
                    code="auth_required",
                )
            return redirect("/")
        return view(*args, **kwargs)

    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            raise RadioError(
                "Please log in to continue.", status=401, code="auth_required"
            )
        if g.user["role"] != "admin":
            raise RadioError(
                "Only the host admin can do that.",
                status=403,
                code="admin_required",
            )
        return view(*args, **kwargs)

    return wrapped


def _log_in(user: dict) -> None:
    session.clear()
    session["user_id"] = user["id"]
    session.permanent = True


@auth_bp.get("/api/auth/me")
@login_required
def api_me():
    return jsonify({"user": g.user})


@auth_bp.post("/api/auth/login")
def api_login():
    data = _json_body()
    user = _radio().authenticate(data.get("identifier"), data.get("password"))
    _log_in(user)
    return jsonify({"user": user})


@auth_bp.post("/api/auth/register")
def api_register():
    data = _json_body()
    user = _radio().register_user(
        data.get("display_name"),
        data.get("username"),
        data.get("password"),
        data.get("email"),
    )
    _log_in(user)
    return jsonify({"user": user}), 201


@auth_bp.post("/api/auth/setup")
def api_setup():
    data = _json_body()
    user = _radio().setup_admin(
        data.get("username"),
        data.get("display_name"),
        data.get("password"),
        data.get("email"),
    )
    _log_in(user)
    return jsonify({"user": user}), 201


@auth_bp.post("/api/auth/logout")
def api_logout():
    session.clear()
    return jsonify({"ok": True})


@auth_bp.post("/api/auth/account")
@login_required
def api_account():
    data = _json_body()
    user = _radio().update_account(
        g.user["id"],
        display_name=data.get("display_name"),
        email=data.get("email"),
        current_password=data.get("current_password"),
        new_password=data.get("new_password"),
    )
    return jsonify({"user": user})
