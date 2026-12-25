from __future__ import annotations

from flask import Blueprint, current_app
from sqlalchemy import text

from ..extensions import db
from . import ok


bp = Blueprint("health", __name__)


@bp.get("/healthz")
def healthz():
    return ok({"status": "ok", "service": "tuniradio"})


@bp.get("/readyz")
def readyz():
    try:
        db.session.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        current_app.logger.exception("Database readiness check failed")
        db_ok = False
    if not db_ok:
        return ok({"status": "not_ready", "database": False}, status=503)
    return ok({"status": "ready", "database": True})
