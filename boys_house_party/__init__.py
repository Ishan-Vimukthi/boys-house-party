"""Boys House Party application factory."""

from __future__ import annotations

import atexit
import os
from datetime import timedelta

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from .auth import auth_bp
from .db import get_or_create_secret, init_db
from .radio import RadioError, RadioService
from .routes import bp
from .scheduler import TickScheduler


def _env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a whole number.") from exc


def _env_float(name: str, default: float) -> float:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    try:
        return float(value)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a number.") from exc


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off"}


def create_app(test_config: dict | None = None, *, clock=None) -> Flask:
    """Create and wire the Flask app.

    ``clock`` is injectable so the scheduler and reset logic can be tested
    deterministically without sleeping.
    """

    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    default_db = os.path.join(app.instance_path, "boys_house_party.sqlite3")
    app.config.from_mapping(
        DATABASE_PATH=os.environ.get("DATABASE_PATH", default_db),
        QUEUE_TIMEZONE=os.environ.get("QUEUE_TIMEZONE", "Asia/Colombo"),
        QUEUE_RESET_HOUR=_env_int("QUEUE_RESET_HOUR", 6),
        TRACK_START_DELAY_MS=_env_int("TRACK_START_DELAY_MS", 1800),
        SCHEDULER_INTERVAL_SECONDS=_env_float("SCHEDULER_INTERVAL_SECONDS", 0.25),
        START_SCHEDULER=_env_bool("START_SCHEDULER", True),
        LISTENER_TIMEOUT_SECONDS=_env_int("LISTENER_TIMEOUT_SECONDS", 15),
        MAX_QUEUE_ITEMS=_env_int("MAX_QUEUE_ITEMS", 100),
        MAX_NAME_LENGTH=_env_int("MAX_NAME_LENGTH", 32),
        MAX_TRACK_SECONDS=_env_int("MAX_TRACK_SECONDS", 6 * 60 * 60),
        ADDS_PER_MINUTE=_env_int("ADDS_PER_MINUTE", 25),
        METADATA_TIMEOUT_SECONDS=_env_float("METADATA_TIMEOUT_SECONDS", 5.0),
        TRUST_PROXY_HOPS=_env_int("TRUST_PROXY_HOPS", 0),
        ERROR_SKIP_REPORTS=_env_int("ERROR_SKIP_REPORTS", 2),
        ERROR_SKIP_GRACE_MS=_env_int("ERROR_SKIP_GRACE_MS", 8000),
        SEND_FILE_MAX_AGE_DEFAULT=0,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_NAME="bhp_session",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )
    if test_config:
        app.config.update(test_config)

    hops = int(app.config["TRUST_PROXY_HOPS"])
    if hops > 0:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)
    explicit_secure = None
    if test_config and "SESSION_COOKIE_SECURE" in test_config:
        explicit_secure = bool(test_config["SESSION_COOKIE_SECURE"])
    elif os.environ.get("SESSION_COOKIE_SECURE") not in (None, ""):
        explicit_secure = _env_bool("SESSION_COOKIE_SECURE", hops > 0)
    app.config["SESSION_COOKIE_SECURE"] = (
        hops > 0 if explicit_secure is None else explicit_secure
    )

    database_path = os.path.abspath(str(app.config["DATABASE_PATH"]))
    app.config["DATABASE_PATH"] = database_path
    os.makedirs(os.path.dirname(database_path), exist_ok=True)
    init_db(database_path)
    if not app.config.get("SECRET_KEY"):
        app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or get_or_create_secret(
            database_path
        )

    radio = RadioService(
        database_path,
        settings=app.config,
        clock=clock,
    )
    app.extensions["radio"] = radio

    scheduler = TickScheduler(radio, float(app.config["SCHEDULER_INTERVAL_SECONDS"]))
    app.extensions["scheduler"] = scheduler
    if app.config.get("START_SCHEDULER", True) and not app.config.get("TESTING", False):
        scheduler.start()
        atexit.register(scheduler.stop)

    app.register_blueprint(bp)
    app.register_blueprint(auth_bp)

    @app.after_request
    def add_response_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if request.path.startswith("/api/") or request.endpoint == "main.index":
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
        return response

    @app.errorhandler(RadioError)
    def handle_radio_error(error: RadioError):
        response = jsonify(error.to_dict())
        response.status_code = error.status
        for key, value in error.headers.items():
            response.headers[key] = value
        return response

    @app.errorhandler(HTTPException)
    def handle_http_error(error: HTTPException):
        if not request.path.startswith("/api/"):
            return error
        messages = {
            404: "That API endpoint doesn't exist.",
            405: "That method isn't allowed here.",
        }
        response = jsonify(
            {
                "error": messages.get(error.code, error.description or "Request failed."),
                "code": "http_error",
            }
        )
        response.status_code = error.code or 500
        return response

    @app.errorhandler(500)
    def handle_server_error(error):
        if request.path.startswith("/api/"):
            return (
                jsonify(
                    {
                        "error": "The radio hit a wrong note. Please try again.",
                        "code": "server_error",
                    }
                ),
                500,
            )
        return error

    return app


__all__ = ["create_app"]
