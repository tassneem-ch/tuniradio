from __future__ import annotations

from flask import Blueprint, g, request

from ..security import current_user_or_none
from ..services import jobs as job_service
from . import ok, page_meta


bp = Blueprint("broadcasts", __name__, url_prefix="/api/v1")


@bp.get("/broadcasts")
def list_broadcasts():
    user = current_user_or_none()
    q = request.args.get("q")
    station_id = request.args.get("station_id")
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 100)
    offset = max(request.args.get("offset", default=0, type=int), 0)
    rows, total = job_service.list_broadcasts(user=user, q=q, station_id=station_id, limit=limit, offset=offset)
    return ok([job_service.serialize_broadcast(b) for b in rows], meta=page_meta(total, limit, offset))


@bp.get("/broadcasts/<broadcast_id>")
def get_broadcast(broadcast_id: str):
    user = current_user_or_none()
    broadcast = job_service.get_broadcast_for_user(broadcast_id, user)
    return ok(job_service.serialize_broadcast(broadcast, detail=True))


@bp.get("/broadcasts/<broadcast_id>/transcript")
def get_transcript(broadcast_id: str):
    user = current_user_or_none()
    broadcast = job_service.get_broadcast_for_user(broadcast_id, user)
    transcript = job_service.get_transcript(broadcast)
    if transcript is None:
        return ok({"broadcast_id": broadcast.id, "transcript": None, "segments": []})
    return ok(
        {
            "broadcast_id": broadcast.id,
            "transcript": {
                "id": transcript.id,
                "language_code": transcript.language_code,
                "is_primary": transcript.is_primary,
                "full_text": transcript.full_text,
                "word_count": transcript.word_count,
                "duration_ms": transcript.duration_ms,
                "created_at": transcript.created_at.isoformat() if transcript.created_at else None,
            },
            "segments": [job_service.serialize_segment(s) for s in transcript.segments],
        }
    )
