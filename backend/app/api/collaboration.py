from __future__ import annotations

from flask import Blueprint, g, request

from ..errors import NotFoundError, ValidationError
from ..extensions import db
from ..models import Entity
from ..schemas import (
    CollaborationCreateIn,
    CollaborationUpdateIn,
    ExpertiseCreateIn,
    ParticipantCreateIn,
    RecommendationReviewIn,
    RelationshipCreateIn,
)
from ..security import audit, auth_required, current_user_or_none
from ..services import collaboration as collaboration_service
from ..services import jobs as job_service
from . import ok, page_meta, parse


bp = Blueprint("collaboration", __name__, url_prefix="/api/v1")


# ---------------------------------------------------------------------------
# Recommendations
# ---------------------------------------------------------------------------


@bp.get("/recommendations")
def list_recommendations():
    user = current_user_or_none()
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 100)
    offset = max(0, request.args.get("offset", default=0, type=int))
    rows, total = collaboration_service.list_recommendations(
        user,
        status=request.args.get("status"),
        recommendation_type=request.args.get("type") or request.args.get("recommendation_type"),
        station_id=request.args.get("station_id"),
        entity_id=request.args.get("entity_id"),
        limit=limit,
        offset=offset,
    )
    meta = page_meta(total, limit, offset)
    meta["disclaimer"] = collaboration_service.DISCLAIMER
    return ok(rows, meta=meta)


@bp.get("/recommendations/<recommendation_id>")
def get_recommendation(recommendation_id: str):
    user = current_user_or_none()
    return ok(collaboration_service.get_recommendation_for_user(recommendation_id, user))


@bp.post("/recommendations/generate")
@auth_required("admin", "researcher")
def generate_recommendations():
    result = collaboration_service.generate_recommendations(commit=False)
    audit(
        "recommendation.generate",
        "collaboration_recommendation",
        None,
        {"created": result["created"], "updated": result["updated"], "removed": result["removed"]},
    )
    db.session.commit()
    return ok(result)


def _review_recommendation(recommendation_id: str):
    payload = parse(RecommendationReviewIn)
    rec = collaboration_service.review_recommendation(recommendation_id, g.user, payload)
    audit(
        "recommendation.review",
        "collaboration_recommendation",
        rec.id,
        {"status": rec.status, "creates_collaboration": False},
    )
    serialized = collaboration_service.serialize_recommendation(rec, g.user)
    if serialized is None:
        raise NotFoundError("Recommendation not found.")
    serialized["workflow_note"] = (
        "Status updated only. Accepting a suggestion never creates a confirmed collaboration record."
    )
    db.session.commit()
    return ok(serialized)


@bp.post("/recommendations/<recommendation_id>/review")
@auth_required("admin", "researcher")
def review_recommendation(recommendation_id: str):
    return _review_recommendation(recommendation_id)


@bp.patch("/recommendations/<recommendation_id>")
@auth_required("admin", "researcher")
def patch_recommendation(recommendation_id: str):
    return _review_recommendation(recommendation_id)


# ---------------------------------------------------------------------------
# Confirmed collaborations (separate from recommendations)
# ---------------------------------------------------------------------------


@bp.get("/collaborations")
def list_collaborations():
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 100)
    offset = max(0, request.args.get("offset", default=0, type=int))
    rows, total = collaboration_service.list_collaborations(
        status=request.args.get("status"),
        station_id=request.args.get("station_id"),
        collaboration_type=request.args.get("type") or request.args.get("collaboration_type"),
        limit=limit,
        offset=offset,
    )
    return ok(
        [collaboration_service.serialize_collaboration(c) for c in rows],
        meta=page_meta(total, limit, offset),
    )


@bp.post("/collaborations")
@auth_required("admin")
def create_collaboration():
    payload = parse(CollaborationCreateIn)
    collab = collaboration_service.create_collaboration(payload, g.user)
    audit("collaboration.create", "collaboration", collab.id, {"status": collab.status})
    serialized = collaboration_service.serialize_collaboration(collab)
    db.session.commit()
    return ok(serialized, status=201)


@bp.get("/collaborations/<collaboration_id>")
def get_collaboration(collaboration_id: str):
    collab = collaboration_service.get_collaboration(collaboration_id)
    return ok(collaboration_service.serialize_collaboration(collab))


@bp.patch("/collaborations/<collaboration_id>")
@auth_required("admin")
def update_collaboration(collaboration_id: str):
    collab = collaboration_service.get_collaboration(collaboration_id)
    payload = parse(CollaborationUpdateIn)
    collab = collaboration_service.update_collaboration(collab, payload, g.user)
    audit(
        "collaboration.update",
        "collaboration",
        collab.id,
        {"status": collab.status, "verification_status": collab.verification_status},
    )
    serialized = collaboration_service.serialize_collaboration(collab)
    db.session.commit()
    return ok(serialized)


# ---------------------------------------------------------------------------
# Experts, participants and evidence-backed expertise
# ---------------------------------------------------------------------------


@bp.get("/experts")
def list_experts():
    user = current_user_or_none()
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 100)
    offset = max(0, request.args.get("offset", default=0, type=int))
    rows, total = collaboration_service.list_experts(
        user,
        topic=request.args.get("topic"),
        q=request.args.get("q"),
        limit=limit,
        offset=offset,
    )
    meta = page_meta(total, limit, offset)
    meta["evidence_rule"] = collaboration_service.EXPERTISE_RULE
    return ok(rows, meta=meta)


@bp.post("/broadcasts/<broadcast_id>/participants")
@auth_required("admin", "researcher")
def add_participant(broadcast_id: str):
    broadcast = job_service.get_broadcast_for_user(broadcast_id, g.user)
    payload = parse(ParticipantCreateIn)
    participant = collaboration_service.add_participant(broadcast, payload, g.user)
    audit(
        "broadcast.participant.create",
        "broadcast",
        broadcast.id,
        {"participant_id": participant.id, "role": participant.role},
    )
    serialized = collaboration_service.serialize_participant(participant)
    db.session.commit()
    return ok(serialized, status=201)


@bp.post("/entities/<entity_id>/expertise")
@auth_required("admin", "researcher")
def add_expertise(entity_id: str):
    person = db.session.get(Entity, entity_id)
    if person is None or person.merged_into_id is not None:
        raise NotFoundError("Entity not found.")
    payload = parse(ExpertiseCreateIn)
    expertise = collaboration_service.add_expertise(person, payload, g.user)
    audit(
        "entity.expertise.create",
        "entity",
        person.id,
        {"expertise_id": expertise.id},
    )
    serialized = collaboration_service.serialize_expertise(expertise, g.user)
    db.session.commit()
    return ok(serialized, status=201)


# ---------------------------------------------------------------------------
# Evidence-backed entity relationships
# ---------------------------------------------------------------------------


@bp.get("/entities/<entity_id>/relationships")
def list_entity_relationships(entity_id: str):
    user = current_user_or_none()
    entity = db.session.get(Entity, entity_id)
    if entity is None or entity.merged_into_id is not None:
        raise NotFoundError("Entity not found.")
    rows = collaboration_service.list_relationships_for_entity(entity.id, user)
    return ok(rows, meta={"total": len(rows)})


@bp.post("/entities/<entity_id>/relationships")
@auth_required("admin", "researcher")
def add_entity_relationship(entity_id: str):
    source = db.session.get(Entity, entity_id)
    if source is None or source.merged_into_id is not None:
        raise NotFoundError("Entity not found.")
    payload = parse(RelationshipCreateIn)
    rel = collaboration_service.add_relationship(source, payload, g.user)
    audit(
        "entity.relationship.create",
        "entity",
        source.id,
        {"relationship_id": rel.id, "relationship_type": rel.relationship_type},
    )
    serialized = collaboration_service.serialize_relationship(rel, g.user)
    if serialized is None:
        raise ValidationError("Relationship evidence is not accessible.")
    db.session.commit()
    return ok(serialized, status=201)


# ---------------------------------------------------------------------------
# Relationship graph data
# ---------------------------------------------------------------------------


@bp.get("/graph")
def get_graph():
    user = current_user_or_none()
    include_dismissed = request.args.get("include_dismissed", "").lower() in {"1", "true", "yes"}
    return ok(collaboration_service.graph_data(user, include_dismissed=include_dismissed))
