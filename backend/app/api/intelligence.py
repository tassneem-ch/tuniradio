from __future__ import annotations

from flask import Blueprint, g, request
from sqlalchemy import func, or_, select

from ..errors import NotFoundError
from ..extensions import db
from ..models import Broadcast, BroadcastTopic, Entity, EntityAlias, EntityMention, Station, Topic
from ..security import current_user_or_none
from ..services.collaboration import entity_profile_fields
from ..services.jobs import _broadcast_access_filter, serialize_broadcast, serialize_job  # noqa: F401
from . import ok, page_meta


bp = Blueprint("intelligence", __name__, url_prefix="/api/v1")


def _topic_count(user, topic_id: str) -> int:
    q = select(func.count(BroadcastTopic.id)).join(Broadcast, BroadcastTopic.broadcast_id == Broadcast.id).where(BroadcastTopic.topic_id == topic_id)
    access = _broadcast_access_filter(user)
    if access is not None:
        q = q.where(access)
    return int(db.session.scalar(q) or 0)


@bp.get("/topics")
def list_topics():
    user = current_user_or_none()
    rows = list(db.session.scalars(select(Topic).where(Topic.is_active.is_(True)).order_by(Topic.name_en.asc())))
    return ok(
        [
            {
                "id": t.id,
                "slug": t.slug,
                "name_en": t.name_en,
                "name_ar": t.name_ar,
                "name_fr": t.name_fr,
                "description": t.description,
                "parent_id": t.parent_id,
                "taxonomy_version": t.taxonomy_version,
                "broadcast_count": _topic_count(user, t.id),
            }
            for t in rows
        ]
    )


@bp.get("/topics/<slug>")
def get_topic(slug: str):
    user = current_user_or_none()
    topic = db.session.scalar(select(Topic).where(Topic.slug == slug))
    if topic is None:
        raise NotFoundError("Topic not found.")
    q = (
        select(Broadcast)
        .join(BroadcastTopic, BroadcastTopic.broadcast_id == Broadcast.id)
        .where(BroadcastTopic.topic_id == topic.id)
        .order_by(Broadcast.created_at.desc())
        .limit(20)
    )
    access = _broadcast_access_filter(user)
    if access is not None:
        q = q.where(access)
    broadcasts = list(db.session.scalars(q))
    return ok(
        {
            "id": topic.id,
            "slug": topic.slug,
            "name_en": topic.name_en,
            "name_ar": topic.name_ar,
            "name_fr": topic.name_fr,
            "description": topic.description,
            "taxonomy_version": topic.taxonomy_version,
            "broadcast_count": _topic_count(user, topic.id),
            "recent_broadcasts": [serialize_broadcast(b) for b in broadcasts],
        }
    )


@bp.get("/entities")
def list_entities():
    user = current_user_or_none()
    q_text = request.args.get("q")
    entity_type = request.args.get("type")
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 100)
    offset = max(0, request.args.get("offset", default=0, type=int))
    base = select(Entity).where(Entity.merged_into_id.is_(None))
    count_base = select(func.count(Entity.id)).where(Entity.merged_into_id.is_(None))
    if q_text:
        pattern = f"%{q_text.strip()}%"
        entity_filter = or_(
            Entity.canonical_name.ilike(pattern),
            Entity.name_ar.ilike(pattern),
            Entity.name_fr.ilike(pattern),
            Entity.aliases.any(EntityAlias.alias.ilike(pattern)),
        )
        base = base.where(entity_filter)
        count_base = count_base.where(entity_filter)
    if entity_type:
        base = base.where(Entity.entity_type == entity_type)
        count_base = count_base.where(Entity.entity_type == entity_type)
    total = int(db.session.scalar(count_base) or 0)
    rows = list(db.session.scalars(base.order_by(Entity.canonical_name.asc()).limit(limit).offset(offset)))
    result = []
    access = _broadcast_access_filter(user)
    for e in rows:
        mq = select(func.count(EntityMention.id)).join(Broadcast, EntityMention.broadcast_id == Broadcast.id).where(EntityMention.entity_id == e.id)
        if access is not None:
            mq = mq.where(access)
        result.append(
            {
                "id": e.id,
                "canonical_name": e.canonical_name,
                "entity_type": e.entity_type,
                "name_ar": e.name_ar,
                "name_fr": e.name_fr,
                "website_url": e.website_url,
                "description": e.description,
                "verification_status": e.verification_status,
                "mention_count": int(db.session.scalar(mq) or 0),
            }
        )
    return ok(result, meta=page_meta(total, limit, offset))


@bp.get("/entities/<entity_id>")
def get_entity(entity_id: str):
    user = current_user_or_none()
    entity = db.session.get(Entity, entity_id)
    if entity is None or entity.merged_into_id is not None:
        raise NotFoundError("Entity not found.")
    access = _broadcast_access_filter(user)
    mq = (
        select(EntityMention, Broadcast)
        .join(Broadcast, EntityMention.broadcast_id == Broadcast.id)
        .where(EntityMention.entity_id == entity.id)
        .order_by(Broadcast.created_at.desc())
        .limit(50)
    )
    if access is not None:
        mq = mq.where(access)
    mentions = list(db.session.execute(mq))
    return ok(
        {
            "id": entity.id,
            "canonical_name": entity.canonical_name,
            "entity_type": entity.entity_type,
            "name_ar": entity.name_ar,
            "name_fr": entity.name_fr,
            "country_code": entity.country_code,
            "website_url": entity.website_url,
            "description": entity.description,
            "verification_status": entity.verification_status,
            "aliases": [{"alias": a.alias, "language_code": a.language_code} for a in entity.aliases],
            "mentions": [
                {
                    "broadcast_id": b.id,
                    "broadcast_title": b.title,
                    "visibility": b.visibility,
                    "segment_id": m.transcript_segment_id,
                    "surface_text": m.surface_text,
                    "verification_status": m.verification_status,
                }
                for m, b in mentions
            ],
            **entity_profile_fields(entity, user),
        }
    )
