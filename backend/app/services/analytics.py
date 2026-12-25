from __future__ import annotations

from datetime import datetime, timezone

from flask import current_app
from sqlalchemy import func, select

from ..extensions import db
from ..models import (
    AudioFile,
    Broadcast,
    BroadcastTopic,
    Entity,
    EntityMention,
    ProcessingJob,
    Station,
    Topic,
    Transcript,
    User,
    utcnow,
)
from .audio import stored_bytes
from .jobs import serialize_broadcast, serialize_job


def overview(user: User) -> dict:
    now = utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

    stations_count = int(db.session.scalar(select(func.count(Station.id))) or 0)
    completed_count = int(
        db.session.scalar(select(func.count(ProcessingJob.id)).where(ProcessingJob.status == "completed")) or 0
    )
    total_duration_ms = int(
        db.session.scalar(select(func.coalesce(func.sum(Transcript.duration_ms), 0))) or 0
    )
    global_today = int(
        db.session.scalar(
            select(func.count(ProcessingJob.id)).where(
                ProcessingJob.created_at >= day_start, ProcessingJob.status != "cancelled"
            )
        )
        or 0
    )
    if user.has_role("admin", "researcher"):
        recent_jobs = list(
            db.session.scalars(select(ProcessingJob).order_by(ProcessingJob.created_at.desc()).limit(8))
        )
    else:
        recent_jobs = list(
            db.session.scalars(
                select(ProcessingJob)
                .where(ProcessingJob.requested_by == user.id)
                .order_by(ProcessingJob.created_at.desc())
                .limit(8)
            )
        )
    if user.has_role("admin", "researcher"):
        recent_broadcasts = list(db.session.scalars(select(Broadcast).order_by(Broadcast.created_at.desc()).limit(8)))
    else:
        recent_broadcasts = list(
            db.session.scalars(
                select(Broadcast)
                .where((Broadcast.visibility == "public") | (Broadcast.created_by == user.id))
                .order_by(Broadcast.created_at.desc())
                .limit(8)
            )
        )
    access = None
    if not user.has_role("admin", "researcher"):
        access = (Broadcast.visibility == "public") | (Broadcast.created_by == user.id)
    topic_q = (
        select(Topic.name_en, Topic.slug, func.count(BroadcastTopic.id).label("count"))
        .join(BroadcastTopic, BroadcastTopic.topic_id == Topic.id)
        .join(Broadcast, BroadcastTopic.broadcast_id == Broadcast.id)
        .group_by(Topic.id, Topic.name_en, Topic.slug)
        .order_by(func.count(BroadcastTopic.id).desc())
        .limit(5)
    )
    org_q = (
        select(Entity.id, Entity.canonical_name, func.count(EntityMention.id).label("count"))
        .join(EntityMention, EntityMention.entity_id == Entity.id)
        .join(Broadcast, EntityMention.broadcast_id == Broadcast.id)
        .where(Entity.entity_type == "organization")
        .group_by(Entity.id, Entity.canonical_name)
        .order_by(func.count(EntityMention.id).desc())
        .limit(5)
    )
    if access is not None:
        topic_q = topic_q.where(access)
        org_q = org_q.where(access)
    topic_rows = list(db.session.execute(topic_q))
    org_rows = list(db.session.execute(org_q))
    return {
        "totals": {
            "stations": stations_count,
            "processed_broadcasts": completed_count,
            "audio_duration_ms": total_duration_ms,
            "broadcasts_with_transcripts": completed_count,
        },
        "usage": {
            "jobs_today": global_today,
            "daily_job_limit": int(current_app.config["DAILY_JOB_LIMIT"]),
            "storage_bytes": stored_bytes(),
            "storage_limit_bytes": int(current_app.config["MAX_STORAGE_BYTES"]),
        },
        "recent_jobs": [serialize_job(j) for j in recent_jobs],
        "recent_broadcasts": [serialize_broadcast(b) for b in recent_broadcasts],
        "topics": [{"name": name, "slug": slug, "count": int(count)} for name, slug, count in topic_rows],
        "organizations": [{"id": eid, "name": name, "count": int(count)} for eid, name, count in org_rows],
        "phase_note": "Topics and organisations are deterministic auto-extractions from processed transcripts; no placeholder values are shown.",
    }


def usage_summary() -> dict:
    now = utcnow()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    jobs_today = int(
        db.session.scalar(
            select(func.count(ProcessingJob.id)).where(
                ProcessingJob.created_at >= day_start, ProcessingJob.status != "cancelled"
            )
        )
        or 0
    )
    return {
        "jobs_today": jobs_today,
        "daily_job_limit": int(current_app.config["DAILY_JOB_LIMIT"]),
        "storage_bytes": stored_bytes(),
        "storage_limit_bytes": int(current_app.config["MAX_STORAGE_BYTES"]),
    }
