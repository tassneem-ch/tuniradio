from __future__ import annotations

from datetime import date

from flask import Blueprint, g, request

from ..analysis import ANALYSIS_METHOD, analyze_broadcast
from ..errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from ..extensions import db
from ..models import ModelRun, utcnow
from ..security import audit, current_user_or_none
from ..services import jobs as job_service
from . import ok, page_meta


def _date_arg(name: str):
    value = request.args.get(name)
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"{name} must be YYYY-MM-DD.") from exc


bp = Blueprint("broadcasts", __name__, url_prefix="/api/v1")


@bp.get("/broadcasts")
def list_broadcasts():
    user = current_user_or_none()
    q = request.args.get("q")
    station_id = request.args.get("station_id")
    topic = request.args.get("topic")
    entity_id = request.args.get("entity_id")
    language = request.args.get("language")
    date_from = _date_arg("date_from")
    date_to = _date_arg("date_to")
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 100)
    offset = max(request.args.get("offset", default=0, type=int), 0)
    rows, total = job_service.list_broadcasts(
        user=user,
        q=q,
        station_id=station_id,
        topic=topic,
        entity_id=entity_id,
        date_from=date_from,
        date_to=date_to,
        language=language,
        limit=limit,
        offset=offset,
    )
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


@bp.post("/broadcasts/<broadcast_id>/reanalyze")
def reanalyze_broadcast(broadcast_id: str):
    """Re-run deterministic analysis on the existing primary transcript (no ASR call)."""
    user = current_user_or_none()
    broadcast = job_service.get_broadcast_for_user(broadcast_id, user)
    if user is None or (broadcast.created_by != user.id and not user.has_role("admin", "researcher")):
        raise ForbiddenError("Only the broadcast owner, a researcher or an administrator can re-run analysis.")
    transcript = job_service.get_transcript(broadcast)
    if transcript is None:
        raise ConflictError("Broadcast has no transcript to analyze.")
    run = ModelRun(
        job_id=None,
        stage="analysis",
        provider="deterministic",
        model_name="tuniradio-deterministic",
        model_version=ANALYSIS_METHOD,
        config={"method": ANALYSIS_METHOD, "broadcast_id": broadcast.id},
        status="running",
    )
    db.session.add(run)
    db.session.flush()
    analyze_broadcast(broadcast, transcript, run.id)
    run.status = "completed"
    run.finished_at = utcnow()
    audit("broadcast.reanalyze", "broadcast", broadcast.id, {"model_run_id": run.id})
    db.session.commit()
    return ok(job_service.serialize_analysis(broadcast.id))
