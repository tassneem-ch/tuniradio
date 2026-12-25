from __future__ import annotations

from flask import Blueprint, g

from ..security import auth_required
from ..services import analytics as analytics_service
from . import ok


bp = Blueprint("analytics", __name__, url_prefix="/api/v1")


@bp.get("/analytics/overview")
@auth_required()
def overview():
    return ok(analytics_service.overview(g.user))


@bp.get("/analytics/usage")
@auth_required("admin")
def usage():
    return ok(analytics_service.usage_summary())
