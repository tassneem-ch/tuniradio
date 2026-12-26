from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path

from flask import Flask, current_app, g, jsonify, request, send_from_directory
from flask_login import current_user
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import Config
from .errors import AppError, NotFoundError, error_response, register_error_handlers
from .extensions import db, login_manager, migrate
from .security import check_csrf, verify_api_token
from .storage import init_storage


def create_app(config_class=Config, overrides: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=None, static_url_path=None)
    app.config.from_object(config_class)
    if overrides:
        app.config.update(overrides)
    # sslnegotiation is a PostgreSQL-only connect arg; SQLite (used by the
    # test suite) rejects unknown kwargs, so drop it for non-Postgres URLs.
    if not str(app.config["SQLALCHEMY_DATABASE_URI"]).startswith(("postgres://", "postgresql://", "postgresql+")):
        engine_options = dict(app.config.get("SQLALCHEMY_ENGINE_OPTIONS") or {})
        engine_options.pop("connect_args", None)
        app.config["SQLALCHEMY_ENGINE_OPTIONS"] = engine_options
    app.config["MAX_CONTENT_LENGTH"] = int(app.config["MAX_AUDIO_BYTES"]) + 1024 * 1024
    app.config["FRONTEND_DIST"] = Path(app.config["FRONTEND_DIST"])
    app.config["STATIC_ASSETS_DIR"] = app.config["FRONTEND_DIST"] / "assets"
    app.json.sort_keys = False
    app.config.setdefault("PROPAGATE_EXCEPTIONS", False)

    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    login_manager.login_view = None
    init_storage(app)

    if os.getenv("TRUST_PROXY", "").lower() in {"1", "true", "yes"}:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @login_manager.user_loader
    def load_user(user_id: str):
        from .models import User

        return db.session.get(User, user_id)

    @login_manager.unauthorized_handler
    def unauthorized():
        return error_response("unauthorized", "Authentication required.", 401, None, getattr(g, "request_id", None))

    from .api.analytics import bp as analytics_bp
    from .api.audio import bp as audio_bp
    from .api.auth import bp as auth_bp
    from .api.broadcasts import bp as broadcasts_bp
    from .api.collaboration import bp as collaboration_bp
    from .api.health import bp as health_bp
    from .api.intelligence import bp as intelligence_bp
    from .api.jobs import bp as jobs_bp
    from .api.stations import bp as stations_bp

    for bp in (
        health_bp,
        auth_bp,
        stations_bp,
        audio_bp,
        jobs_bp,
        broadcasts_bp,
        analytics_bp,
        intelligence_bp,
        collaboration_bp,
    ):
        app.register_blueprint(bp)

    register_error_handlers(app)
    from .cli import register_cli

    register_cli(app)

    @app.before_request
    def before_request():
        g.request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex
        g.user = None
        g.auth_type = None
        g.api_token = None
        # Reset Flask-Login's app-context cache so every request reloads the
        # identity from its own session cookie or bearer token.
        g.pop("_login_user", None)
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            raw = auth_header.removeprefix("Bearer ").strip()
            result = verify_api_token(raw) if raw else None
            if result is None:
                raise AppError("Invalid or expired API token.", status_code=401, code="unauthorized")
            g.user, g.api_token = result
            g.auth_type = "token"
        elif current_user.is_authenticated:
            g.user = current_user._get_current_object()
            g.auth_type = "session"
        check_csrf()

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(self), geolocation=()")
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        if not app.config.get("TESTING"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; media-src 'self' blob:; connect-src 'self'; img-src 'self' data:; "
                "style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; base-uri 'self'",
            )
        return response

    @app.get("/assets/<path:filename>")
    def static_assets(filename: str):
        directory = app.config["STATIC_ASSETS_DIR"]
        if not directory.is_dir():
            raise NotFoundError("Asset not found.")
        return send_from_directory(directory, filename)

    @app.get("/", defaults={"path": ""})
    @app.get("/<path:path>")
    def spa(path: str):
        if path.startswith("api/") or path in {"healthz", "readyz"}:
            raise NotFoundError("Route not found.")
        index = app.config["FRONTEND_DIST"] / "index.html"
        if index.is_file():
            return send_from_directory(app.config["FRONTEND_DIST"], "index.html")
        return jsonify(
            {
                "data": {
                    "service": "TuniRadio API",
                    "status": "frontend_not_built",
                    "docs": "/docs/phase-0-report.md",
                },
                "meta": {"request_id": getattr(g, "request_id", None)},
            }
        )

    return app
