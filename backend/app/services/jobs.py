from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flask import current_app
from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from ..errors import ConflictError, ForbiddenError, NotFoundError, QuotaExceededError, ValidationError
from ..extensions import db
from ..models import (
    AudioFile,
    Broadcast,
    BroadcastKeyword,
    BroadcastLanguage,
    BroadcastSummary,
    BroadcastTopic,
    Entity,
    EntityMention,
    JobEvent,
    ProcessingJob,
    Station,
    Topic,
    Transcript,
    TranscriptSegment,
    User,
    utcnow,
)
from ..schemas import JobCreateIn
from ..security import audit


_DAY_START = lambda now: now.replace(hour=0, minute=0, second=0, microsecond=0)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def trigger_worker(job_id: str) -> bool:
    """Best-effort call to the authenticated Modal trigger; queued jobs are the fallback."""
    url = current_app.config.get("MODAL_TRIGGER_URL") or ""
    secret = current_app.config.get("MODAL_TRIGGER_SECRET") or ""
    if not url or not secret:
        return False
    try:
        import requests

        response = requests.post(
            url,
            json={"job_id": job_id},
            headers={"X-TuniRadio-Trigger": secret},
            timeout=float(current_app.config.get("MODAL_TRIGGER_TIMEOUT_SECONDS", 3)),
        )
        if response.status_code >= 400:
            current_app.logger.warning("Modal trigger returned %s for job %s", response.status_code, job_id)
            return False
        return True
    except Exception as exc:  # trigger failure must never lose a committed job
        current_app.logger.warning("Modal trigger failed for job %s: %s", job_id, exc)
        return False


def job_event(job: ProcessingJob, from_status: str | None, to_status: str, message: str | None = None, meta: dict | None = None) -> None:
    db.session.add(
        JobEvent(job_id=job.id, from_status=from_status, to_status=to_status, attempt=job.attempts, message=message, meta=meta or {})
    )


def serialize_job(job: ProcessingJob, *, detail: bool = False) -> dict:
    data = {
        "id": job.id,
        "job_type": job.job_type,
        "audio_id": job.audio_file_id,
        "broadcast_id": job.broadcast_id,
        "status": job.status,
        "progress_pct": job.progress_pct,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "blocked_reason": job.blocked_reason,
        "error_code": job.error_code,
        "error_message": job.error_message,
        "failure_class": job.failure_class,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
    }
    if detail:
        data["events"] = [
            {
                "from_status": e.from_status,
                "to_status": e.to_status,
                "attempt": e.attempt,
                "message": e.message,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in job.events
        ]
    return data


def create_job(user: User, payload: JobCreateIn, idempotency_key: str | None = None) -> tuple[ProcessingJob, bool]:
    idempotency_key = (idempotency_key or "").strip()[:200] or None
    if idempotency_key:
        existing = db.session.scalar(
            select(ProcessingJob).where(
                ProcessingJob.requested_by == user.id, ProcessingJob.idempotency_key == idempotency_key
            )
        )
        if existing is not None:
            return existing, False

    audio = db.session.get(AudioFile, payload.audio_id)
    if audio is None:
        raise ValidationError("Unknown audio_id.")
    if audio.owner_user_id != user.id and not user.has_role("admin", "researcher"):
        raise ForbiddenError("You do not have access to this audio.")
    if audio.status not in {"uploaded", "validated"}:
        raise ValidationError("Audio must be uploaded and accepted before a job can be submitted.")
    if audio.station_id != payload.station_id:
        raise ValidationError("station_id does not match the uploaded audio.")
    if db.session.get(Station, payload.station_id) is None:
        raise ValidationError("Unknown station_id.")
    if payload.visibility == "internal" and not user.has_role("admin", "researcher"):
        raise ForbiddenError("Only researchers and administrators can create internal broadcasts.")

    now = utcnow()
    day_start = _DAY_START(now)
    global_today = int(
        db.session.scalar(
            select(func.count(ProcessingJob.id)).where(
                ProcessingJob.created_at >= day_start, ProcessingJob.status != "cancelled"
            )
        )
        or 0
    )
    user_today = int(
        db.session.scalar(
            select(func.count(ProcessingJob.id)).where(
                ProcessingJob.requested_by == user.id,
                ProcessingJob.created_at >= day_start,
                ProcessingJob.status != "cancelled",
            )
        )
        or 0
    )
    if global_today >= int(current_app.config["DAILY_JOB_LIMIT"]):
        raise QuotaExceededError(
            "Daily processing capacity is temporarily exhausted.",
            details={"limit": int(current_app.config["DAILY_JOB_LIMIT"]), "retry_after_seconds": 3600},
        )
    if user_today >= int(current_app.config["DAILY_USER_JOB_LIMIT"]):
        raise QuotaExceededError(
            "Your daily submission limit has been reached.",
            details={"limit": int(current_app.config["DAILY_USER_JOB_LIMIT"]), "retry_after_seconds": 3600},
        )

    title = (payload.title or audio.original_filename or "Untitled broadcast").strip()[:300]
    broadcast = Broadcast(
        station_id=payload.station_id,
        audio_file_id=audio.id,
        title=title,
        description=payload.description,
        broadcast_date=payload.broadcast_date,
        broadcast_time=payload.broadcast_time,
        source_note=payload.source_note,
        visibility=payload.visibility,
        created_by=user.id,
    )
    db.session.add(broadcast)
    db.session.flush()
    job = ProcessingJob(
        audio_file_id=audio.id,
        broadcast_id=broadcast.id,
        requested_by=user.id,
        idempotency_key=idempotency_key,
        options=payload.options or {},
        status="queued",
        progress_pct=0,
        attempts=0,
        max_attempts=int(current_app.config["WORKER_MAX_ATTEMPTS"]),
        next_attempt_at=now,
    )
    db.session.add(job)
    db.session.flush()
    job_event(job, None, "queued", "Job accepted for processing.")
    audit("job.create", "processing_job", job.id, {"audio_id": audio.id})
    db.session.commit()
    trigger_worker(job.id)
    return job, True


def get_job_for_user(job_id: str, user: User) -> ProcessingJob:
    job = db.session.scalar(
        select(ProcessingJob)
        .options(
            selectinload(ProcessingJob.events),
            selectinload(ProcessingJob.audio_file),
            selectinload(ProcessingJob.broadcast),
        )
        .where(ProcessingJob.id == job_id)
    )
    if job is None:
        raise NotFoundError("Job not found.")
    if job.requested_by != user.id and not user.has_role("admin", "researcher"):
        raise NotFoundError("Job not found.")
    return job


def list_jobs(user: User, *, status: str | None = None, limit: int = 50, offset: int = 0) -> tuple[list[ProcessingJob], int]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    base = select(ProcessingJob)
    count_q = select(func.count(ProcessingJob.id))
    filters = []
    if not user.has_role("admin", "researcher"):
        filters.append(ProcessingJob.requested_by == user.id)
    if status:
        if status not in {"pending", "queued", "processing", "transcribing", "analyzing", "completed", "failed", "cancelled"}:
            raise ValidationError("Invalid job status filter.")
        filters.append(ProcessingJob.status == status)
    for f in filters:
        base = base.where(f)
        count_q = count_q.where(f)
    total = int(db.session.scalar(count_q) or 0)
    jobs = list(
        db.session.scalars(
            base.options(selectinload(ProcessingJob.events), selectinload(ProcessingJob.audio_file), selectinload(ProcessingJob.broadcast))
            .order_by(ProcessingJob.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return jobs, total


def cancel_job(job: ProcessingJob, user: User, reason: str | None = None) -> ProcessingJob:
    if job.requested_by != user.id and not user.has_role("admin"):
        raise ForbiddenError("Only the requester or an administrator can cancel this job.")
    if job.status in {"completed", "failed", "cancelled"}:
        raise ConflictError("Job is already finished.")
    job.cancel_requested_at = utcnow()
    if job.status == "queued":
        old = job.status
        job.status = "cancelled"
        job.completed_at = utcnow()
        job_event(job, old, "cancelled", reason or "Cancelled by user.")
        audit("job.cancel", "processing_job", job.id)
    db.session.commit()
    return job


def retry_job(job: ProcessingJob, user: User) -> ProcessingJob:
    if job.requested_by != user.id and not user.has_role("admin"):
        raise ForbiddenError("Only the requester or an administrator can retry this job.")
    if job.status != "failed":
        raise ConflictError("Only failed jobs can be retried.")
    old = job.status
    job.status = "queued"
    job.attempts = 0
    job.progress_pct = 0
    job.error_code = None
    job.error_message = None
    job.failure_class = None
    job.blocked_reason = None
    job.next_attempt_at = utcnow()
    job.locked_by = None
    job.locked_at = None
    job.lease_expires_at = None
    job.completed_at = None
    job_event(job, old, "queued", "Retry requested.")
    db.session.commit()
    trigger_worker(job.id)
    return job


def _broadcast_access_filter(user: User | None):
    if user is not None and user.has_role("admin", "researcher"):
        return None
    if user is None:
        return Broadcast.visibility == "public"
    return or_(Broadcast.visibility == "public", Broadcast.created_by == user.id)


def serialize_analysis(broadcast_id: str) -> dict:
    topic_rows = list(
        db.session.execute(
            select(BroadcastTopic, Topic)
            .join(Topic, BroadcastTopic.topic_id == Topic.id)
            .where(BroadcastTopic.broadcast_id == broadcast_id)
            .order_by(BroadcastTopic.score.desc(), Topic.name_en.asc())
        )
    )
    keywords = list(
        db.session.scalars(
            select(BroadcastKeyword).where(BroadcastKeyword.broadcast_id == broadcast_id).order_by(BroadcastKeyword.score.desc()).limit(20)
        )
    )
    summaries = list(db.session.scalars(select(BroadcastSummary).where(BroadcastSummary.broadcast_id == broadcast_id)))
    languages = list(db.session.scalars(select(BroadcastLanguage).where(BroadcastLanguage.broadcast_id == broadcast_id).order_by(BroadcastLanguage.share.desc())))
    mentions = list(
        db.session.execute(
            select(EntityMention, Entity)
            .join(Entity, EntityMention.entity_id == Entity.id)
            .where(EntityMention.broadcast_id == broadcast_id)
            .order_by(Entity.canonical_name.asc())
        )
    )
    entity_map: dict[str, dict] = {}
    for mention, entity in mentions:
        item = entity_map.setdefault(
            entity.id,
            {
                "id": entity.id,
                "canonical_name": entity.canonical_name,
                "entity_type": entity.entity_type,
                "verification_status": entity.verification_status,
                "mention_count": 0,
                "segments": [],
            },
        )
        item["mention_count"] += 1
        if mention.transcript_segment_id not in item["segments"]:
            item["segments"].append(mention.transcript_segment_id)
    return {
        "topics": [
            {
                "id": topic.id,
                "slug": topic.slug,
                "name_en": topic.name_en,
                "name_ar": topic.name_ar,
                "name_fr": topic.name_fr,
                "score": bt.score,
                "method": bt.method,
                "verification_status": bt.verification_status,
                "evidence_segment_ids": bt.evidence_segment_ids or [],
            }
            for bt, topic in topic_rows
        ],
        "keywords": [{"keyword": k.keyword, "score": k.score, "method": k.method} for k in keywords],
        "summaries": [
            {
                "type": s.summary_type,
                "content": s.content,
                "method": s.method,
                "is_ai_generated": s.is_ai_generated,
                "verification_status": s.verification_status,
            }
            for s in sorted(summaries, key=lambda s: ["short", "detailed", "key_points"].index(s.summary_type) if s.summary_type in ["short", "detailed", "key_points"] else 99)
        ],
        "languages": [{"language_code": l.language_code, "share": l.share, "method": l.method} for l in languages],
        "entities": list(entity_map.values()),
    }


def serialize_broadcast(broadcast: Broadcast, *, detail: bool = False) -> dict:
    primary = next((t for t in broadcast.transcripts if t.is_primary), None)
    data = {
        "id": broadcast.id,
        "station_id": broadcast.station_id,
        "station_slug": broadcast.station.slug if broadcast.station else None,
        "station_name": broadcast.station.name if broadcast.station else None,
        "title": broadcast.title,
        "description": broadcast.description,
        "broadcast_date": broadcast.broadcast_date.isoformat() if broadcast.broadcast_date else None,
        "broadcast_time": broadcast.broadcast_time.isoformat() if broadcast.broadcast_time else None,
        "timezone": broadcast.timezone,
        "visibility": broadcast.visibility,
        "created_by": broadcast.created_by,
        "created_at": broadcast.created_at.isoformat() if broadcast.created_at else None,
        "has_transcript": primary is not None,
        "transcript_id": primary.id if primary else None,
        "language_code": primary.language_code if primary else None,
        "duration_ms": primary.duration_ms if primary else None,
    }
    if detail:
        data["audio"] = {
            "id": broadcast.audio_file.id,
            "original_filename": broadcast.audio_file.original_filename,
            "mime_type": broadcast.audio_file.mime_type,
            "size_bytes": broadcast.audio_file.size_bytes,
            "duration_ms": broadcast.audio_file.duration_ms,
        }
        data["source_note"] = broadcast.source_note
        data["full_text"] = primary.full_text if primary else None
        data["segments"] = [serialize_segment(s) for s in primary.segments] if primary else []
        data["analysis"] = serialize_analysis(broadcast.id)
    return data


def serialize_segment(segment: TranscriptSegment) -> dict:
    return {
        "id": segment.id,
        "seq": segment.seq,
        "start_ms": segment.start_ms,
        "end_ms": segment.end_ms,
        "text": segment.text,
        "speaker_label": segment.speaker_label,
        "language_code": segment.language_code,
        "confidence": segment.confidence,
    }


def get_broadcast_for_user(broadcast_id: str, user: User | None) -> Broadcast:
    broadcast = db.session.scalar(
        select(Broadcast)
        .options(
            selectinload(Broadcast.transcripts).selectinload(Transcript.segments),
            selectinload(Broadcast.station),
            selectinload(Broadcast.audio_file),
        )
        .where(Broadcast.id == broadcast_id)
    )
    if broadcast is None:
        raise NotFoundError("Broadcast not found.")
    if broadcast.visibility == "public":
        return broadcast
    if user is None:
        raise NotFoundError("Broadcast not found.")
    if user.has_role("admin", "researcher") or broadcast.created_by == user.id:
        return broadcast
    raise NotFoundError("Broadcast not found.")


def list_broadcasts(
    *,
    user: User | None,
    q: str | None = None,
    station_id: str | None = None,
    topic: str | None = None,
    entity_id: str | None = None,
    date_from=None,
    date_to=None,
    language: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Broadcast], int]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    base = select(Broadcast)
    count_q = select(func.count(func.distinct(Broadcast.id)))
    filters = []
    access = _broadcast_access_filter(user)
    if access is not None:
        filters.append(access)
    if station_id:
        filters.append(Broadcast.station_id == station_id)
    if topic:
        filters.append(Broadcast.topics.any(BroadcastTopic.topic.has(Topic.slug == topic)))
    if entity_id:
        filters.append(Broadcast.mentions.any(EntityMention.entity_id == entity_id))
    if language:
        filters.append(Broadcast.languages.any(BroadcastLanguage.language_code == language))
    if date_from is not None:
        filters.append(Broadcast.broadcast_date >= date_from)
    if date_to is not None:
        filters.append(Broadcast.broadcast_date <= date_to)
    if q:
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Broadcast.title.ilike(pattern),
                Broadcast.description.ilike(pattern),
                Broadcast.transcripts.any(
                    or_(
                        Transcript.full_text.ilike(pattern),
                        Transcript.segments.any(TranscriptSegment.text.ilike(pattern)),
                    )
                ),
            )
        )
    for f in filters:
        base = base.where(f)
        count_q = count_q.where(f)
    total = int(db.session.scalar(count_q) or 0)
    rows = list(
        db.session.scalars(
            base.options(
                selectinload(Broadcast.transcripts),
                selectinload(Broadcast.station),
                selectinload(Broadcast.audio_file),
            )
            .order_by(Broadcast.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    return rows, total


def get_transcript(broadcast: Broadcast) -> Transcript | None:
    return next((t for t in broadcast.transcripts if t.is_primary), None)
