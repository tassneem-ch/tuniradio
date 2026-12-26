from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import aliased, selectinload

from ..analysis import normalize_text
from ..errors import ConflictError, NotFoundError, ValidationError
from ..extensions import db
from ..models import (
    Broadcast,
    BroadcastKeyword,
    BroadcastParticipant,
    BroadcastTopic,
    Collaboration,
    CollaborationRecommendation,
    DataSource,
    Entity,
    EntityAlias,
    EntityMention,
    EntityRelationship,
    PersonExpertise,
    RecommendationEvidence,
    Station,
    Topic,
    Transcript,
    TranscriptSegment,
    User,
    utcnow,
)
from ..schemas import (
    CollaborationCreateIn,
    CollaborationUpdateIn,
    ExpertiseCreateIn,
    ParticipantCreateIn,
    RecommendationReviewIn,
    RelationshipCreateIn,
)
from .jobs import _broadcast_access_filter


ALGORITHM_VERSION = "collaboration-rules-v1"
GRAPH_METHOD = "graph-v1"
RECOMMENDATION_STATUSES = {"suggested", "reviewed", "accepted", "dismissed"}
RECOMMENDATION_TYPES = {"station_org", "station_station", "expert_station", "brand_station"}
COLLABORATION_STATUSES = {"proposed", "active", "completed", "cancelled"}
COLLABORATION_TYPES = {
    "station_org",
    "station_station",
    "expert_station",
    "brand_station",
    "programme",
    "other",
}
VERIFICATION_STATUSES = {"unverified", "source_reported", "verified", "disputed", "rejected"}
ENTITY_TYPES = {"person", "organization", "location", "event", "brand", "other"}
PARTICIPANT_ROLES = {"host", "presenter", "guest", "interviewee", "expert", "other"}
INTERVIEW_ROLES = {"guest", "interviewee", "expert"}

ENTITY_MENTION_THRESHOLD = 3.0
SHARED_TOPIC_THRESHOLD = 4.0
EXPERT_STATION_THRESHOLD = 6.0

ALLOWED_REVIEW_TRANSITIONS = {
    "suggested": {"reviewed", "accepted", "dismissed"},
    "reviewed": {"accepted", "dismissed", "suggested"},
    "accepted": {"reviewed"},
    "dismissed": {"reviewed"},
}

DISCLAIMER = (
    "Rule-based suggestion generated from public broadcast evidence. It is not a confirmed "
    "collaboration, and reviewing or accepting it does not create a partnership record."
)
EXPERTISE_RULE = (
    "Only people with verified expertise backed by interview participation (guest, interviewee "
    "or expert) or a registered public source are listed. Incidental mentions never qualify."
)


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def _station_brief(station: Station | None) -> dict | None:
    if station is None:
        return None
    return {
        "id": station.id,
        "slug": station.slug,
        "name": station.name,
        "station_type": station.station_type,
        "country_code": station.country_code,
        "status": station.status,
    }


def _entity_brief(entity: Entity | None) -> dict | None:
    if entity is None:
        return None
    return {
        "id": entity.id,
        "canonical_name": entity.canonical_name,
        "name_ar": entity.name_ar,
        "name_fr": entity.name_fr,
        "entity_type": entity.entity_type,
        "verification_status": entity.verification_status,
    }


def _topic_brief(topic: Topic | None) -> dict | None:
    if topic is None:
        return None
    return {
        "id": topic.id,
        "slug": topic.slug,
        "name_en": topic.name_en,
        "name_ar": topic.name_ar,
        "name_fr": topic.name_fr,
    }


def _segment_context(segment_id: str) -> tuple[str | None, str | None]:
    row = db.session.execute(
        select(Transcript.broadcast_id, Broadcast.title)
        .select_from(TranscriptSegment)
        .join(Transcript, TranscriptSegment.transcript_id == Transcript.id)
        .join(Broadcast, Transcript.broadcast_id == Broadcast.id)
        .where(TranscriptSegment.id == segment_id)
    ).first()
    if row is None:
        return None, None
    return row[0], row[1]


def _is_broadcast_accessible(broadcast: Broadcast, user: User | None) -> bool:
    if user is not None and user.has_role("admin", "researcher"):
        return True
    if broadcast.visibility == "public":
        return True
    return user is not None and broadcast.created_by == user.id


# ---------------------------------------------------------------------------
# Recommendation engine (deterministic, public broadcasts only)
# ---------------------------------------------------------------------------


def _empty_item(
    *,
    key: tuple,
    rec_type: str,
    source_station_id: str | None,
    target_station_id: str | None,
    target_entity_id: str | None,
    title: str,
    score: float,
    score_breakdown: dict,
    rationale: str,
    evidence: list[dict],
) -> dict:
    return {
        "key": key,
        "recommendation_type": rec_type,
        "source_station_id": source_station_id,
        "target_station_id": target_station_id,
        "target_entity_id": target_entity_id,
        "title": title,
        "score": round(float(score), 2),
        "score_breakdown": score_breakdown,
        "rationale": rationale,
        "evidence": [ev for ev in evidence if ev["broadcast_id"] or ev["transcript_segment_id"] or ev["entity_id"]],
    }


def _compute_recommendations() -> list[dict]:
    """Compute evidence-backed suggestions from public broadcasts only.

    The engine is intentionally deterministic: no LLM calls, no audience metrics
    and no recommendations without at least one linked public evidence row.
    """
    stations = {s.id: s for s in db.session.scalars(select(Station))}
    topics_by_id = {t.id: t for t in db.session.scalars(select(Topic))}
    items: list[dict] = []

    # --- Shared public-broadcast topic coverage (used by station/station and experts)
    coverage_rows = db.session.execute(
        select(
            Broadcast.station_id,
            Topic.id,
            Topic.slug,
            Topic.name_en,
            func.count(func.distinct(Broadcast.id)).label("broadcasts"),
        )
        .select_from(BroadcastTopic)
        .join(Broadcast, BroadcastTopic.broadcast_id == Broadcast.id)
        .join(Topic, BroadcastTopic.topic_id == Topic.id)
        .where(Broadcast.visibility == "public", Topic.slug != "other")
        .group_by(Broadcast.station_id, Topic.id, Topic.slug, Topic.name_en)
    ).all()
    coverage: dict[str, dict[str, dict]] = defaultdict(dict)
    for sid, tid, slug, name_en, broadcasts in coverage_rows:
        if sid not in stations:
            continue
        coverage[sid][tid] = {"slug": slug, "name_en": name_en, "broadcasts": int(broadcasts)}

    topic_support_rows = db.session.execute(
        select(
            Broadcast.station_id,
            BroadcastTopic.topic_id,
            Broadcast.id,
            Broadcast.title,
            BroadcastTopic.evidence_segment_ids,
            Broadcast.created_at,
        )
        .select_from(BroadcastTopic)
        .join(Broadcast, BroadcastTopic.broadcast_id == Broadcast.id)
        .where(Broadcast.visibility == "public")
        .order_by(Broadcast.created_at.desc(), Broadcast.id.asc())
    ).all()
    topic_support: dict[tuple[str, str], list[tuple[str, str, str | None]]] = defaultdict(list)
    for sid, tid, bid, title, seg_ids, _created in topic_support_rows:
        if len(topic_support[(sid, tid)]) < 3:
            topic_support[(sid, tid)].append((bid, title, (seg_ids or [None])[0]))

    # --- Aggregated public entity mentions per station
    mention_agg = db.session.execute(
        select(
            Broadcast.station_id,
            Entity.id,
            Entity.canonical_name,
            Entity.entity_type,
            Entity.verification_status,
            func.count(EntityMention.id).label("mentions"),
            func.count(func.distinct(Broadcast.id)).label("broadcasts"),
        )
        .select_from(EntityMention)
        .join(Broadcast, EntityMention.broadcast_id == Broadcast.id)
        .join(Entity, EntityMention.entity_id == Entity.id)
        .where(
            Broadcast.visibility == "public",
            Entity.merged_into_id.is_(None),
            Entity.entity_type.in_(["organization", "brand"]),
            Entity.verification_status != "rejected",
        )
        .group_by(
            Broadcast.station_id,
            Entity.id,
            Entity.canonical_name,
            Entity.entity_type,
            Entity.verification_status,
        )
    ).all()

    mention_topics_rows = db.session.execute(
        select(
            Broadcast.station_id,
            EntityMention.entity_id,
            Topic.id,
            Topic.slug,
            Topic.name_en,
        )
        .select_from(EntityMention)
        .join(Broadcast, EntityMention.broadcast_id == Broadcast.id)
        .join(BroadcastTopic, BroadcastTopic.broadcast_id == Broadcast.id)
        .join(Topic, BroadcastTopic.topic_id == Topic.id)
        .join(Entity, EntityMention.entity_id == Entity.id)
        .where(
            Broadcast.visibility == "public",
            Entity.merged_into_id.is_(None),
            Entity.entity_type.in_(["organization", "brand"]),
            Topic.slug != "other",
        )
        .distinct()
    ).all()
    mention_topics: dict[tuple[str, str], dict[str, tuple[str, str]]] = defaultdict(dict)
    for sid, eid, tid, slug, name_en in mention_topics_rows:
        mention_topics[(sid, eid)][tid] = (slug, f"{name_en} ({slug})")

    mention_rows = db.session.execute(
        select(EntityMention, Broadcast.title, Broadcast.station_id, Broadcast.created_at)
        .select_from(EntityMention)
        .join(Broadcast, EntityMention.broadcast_id == Broadcast.id)
        .where(Broadcast.visibility == "public", EntityMention.entity_id.is_not(None))
        .order_by(Broadcast.created_at.desc(), EntityMention.created_at.asc(), EntityMention.id.asc())
    ).all()
    mention_samples: dict[tuple[str, str], list[tuple[EntityMention, str]]] = defaultdict(list)
    for mention, title, sid, _created in mention_rows:
        bucket = mention_samples[(sid, mention.entity_id)]
        if len(bucket) < 5:
            bucket.append((mention, title))

    for sid, eid, entity_name, entity_type, _verification, mentions, broadcasts in mention_agg:
        station = stations.get(sid)
        if station is None:
            continue
        mentions_i, broadcasts_i = int(mentions), int(broadcasts)
        topic_map = mention_topics.get((sid, eid), {})
        topic_entries = [topic_map[tid] for tid in sorted(topic_map, key=lambda t: topic_map[t])]
        topic_labels = [label for _slug, label in topic_entries]
        topic_slugs = [slug for slug, _label in topic_entries]
        topic_count = len(topic_labels)
        mention_points = 1.0 * min(mentions_i, 10)
        broadcast_points = 2.0 * min(broadcasts_i, 5)
        topic_points = 1.0 * min(topic_count, 6)
        score = mention_points + broadcast_points + topic_points
        if score < ENTITY_MENTION_THRESHOLD:
            continue
        evidence = []
        for mention, btitle in mention_samples.get((sid, eid), []):
            evidence.append(
                {
                    "broadcast_id": mention.broadcast_id,
                    "transcript_segment_id": mention.transcript_segment_id,
                    "entity_id": eid,
                    "evidence_type": "entity_mention",
                    "weight": 1.0,
                    "note": f"Mentioned as '{mention.surface_text}' in public broadcast '{btitle}'.",
                }
            )
        if not evidence:
            continue
        topics_text = ", ".join(topic_labels) if topic_labels else "no non-other topics"
        rec_type = "station_org" if entity_type == "organization" else "brand_station"
        if rec_type == "station_org":
            title = f"Collaboration opportunity: {station.name} and {entity_name}"
            rationale = (
                f"{station.name} publicly mentioned {entity_name} in {mentions_i} transcript segment(s) "
                f"across {broadcasts_i} public broadcast(s), covering {topics_text}. This is a "
                "deterministic rule-based suggestion from public broadcast evidence, not a confirmed partnership."
            )
            source_station_id, target_station_id = sid, None
            key = (rec_type, sid, None, eid)
        else:
            title = f"Brand opportunity: {entity_name} and {station.name}"
            rationale = (
                f"{station.name} publicly mentioned {entity_name} in {mentions_i} transcript segment(s) "
                f"across {broadcasts_i} public broadcast(s), covering {topics_text}. This is a "
                "deterministic rule-based suggestion from public broadcast evidence, not a confirmed partnership."
            )
            source_station_id, target_station_id = None, sid
            key = (rec_type, None, sid, eid)
        items.append(
            _empty_item(
                key=key,
                rec_type=rec_type,
                source_station_id=source_station_id,
                target_station_id=target_station_id,
                target_entity_id=eid,
                title=title,
                score=score,
                score_breakdown={
                    "weights": {"mention": 1.0, "broadcast": 2.0, "topic": 1.0},
                    "mentions": mentions_i,
                    "broadcasts": broadcasts_i,
                    "topics": topic_count,
                    "topic_slugs": topic_slugs,
                    "topic_labels": topic_labels,
                    "components": {
                        "mentions": round(mention_points, 2),
                        "broadcasts": round(broadcast_points, 2),
                        "topics": round(topic_points, 2),
                    },
                    "total": round(score, 2),
                },
                rationale=rationale,
                evidence=evidence,
            )
        )

    # --- Station ⇄ station shared-topic coverage
    ordered_station_ids = sorted(
        coverage.keys(),
        key=lambda s: ((stations[s].name or "").casefold() if s in stations else "", s),
    )
    for i, sid_a in enumerate(ordered_station_ids):
        station_a = stations.get(sid_a)
        if station_a is None:
            continue
        for sid_b in ordered_station_ids[i + 1 :]:
            station_b = stations.get(sid_b)
            if station_b is None:
                continue
            shared = sorted(
                set(coverage[sid_a]) & set(coverage[sid_b]),
                key=lambda t: (coverage[sid_a][t]["name_en"] or "", t),
            )
            if not shared:
                continue
            coverage_a = sum(coverage[sid_a][tid]["broadcasts"] for tid in shared)
            coverage_b = sum(coverage[sid_b][tid]["broadcasts"] for tid in shared)
            topic_points = 3.0 * min(len(shared), 4)
            a_points = 1.0 * min(coverage_a, 5)
            b_points = 1.0 * min(coverage_b, 5)
            score = topic_points + a_points + b_points
            if score < SHARED_TOPIC_THRESHOLD:
                continue
            evidence = []
            for tid in shared:
                support_a = topic_support.get((sid_a, tid), [])
                support_b = topic_support.get((sid_b, tid), [])
                topic_name = coverage[sid_a][tid]["name_en"]
                for sid, other_station, support in (
                    (sid_a, station_b, support_a),
                    (sid_b, station_a, support_b),
                ):
                    if not support:
                        continue
                    bid, title, seg_id = support[0]
                    evidence.append(
                        {
                            "broadcast_id": bid,
                            "transcript_segment_id": seg_id,
                            "entity_id": None,
                            "evidence_type": "shared_topic",
                            "weight": 1.5,
                            "note": (
                                f"Shared topic '{topic_name}': {stations[sid].name} covered it here; "
                                f"{other_station.name} also covers it in public broadcasts."
                            ),
                        }
                    )
            if not evidence:
                continue
            evidence = evidence[:8]
            shared_names = [coverage[sid_a][tid]["name_en"] for tid in shared]
            items.append(
                _empty_item(
                    key=("station_station", sid_a, sid_b, None),
                    rec_type="station_station",
                    source_station_id=sid_a,
                    target_station_id=sid_b,
                    target_entity_id=None,
                    title=f"Shared coverage: {station_a.name} and {station_b.name}",
                    score=score,
                    score_breakdown={
                        "weights": {"shared_topic": 3.0, "station_coverage": 1.0},
                        "shared_topics": [
                            {"slug": coverage[sid_a][tid]["slug"], "name_en": coverage[sid_a][tid]["name_en"]}
                            for tid in shared
                        ],
                        "shared_topic_count": len(shared),
                        "source_broadcasts_on_shared_topics": coverage_a,
                        "target_broadcasts_on_shared_topics": coverage_b,
                        "components": {
                            "shared_topics": round(topic_points, 2),
                            "source_coverage": round(a_points, 2),
                            "target_coverage": round(b_points, 2),
                        },
                        "total": round(score, 2),
                    },
                    rationale=(
                        f"{station_a.name} and {station_b.name} covered {len(shared)} shared public-broadcast "
                        f"topic(s): {', '.join(shared_names)}. This is a rule-based topic-overlap suggestion; "
                        "it does not imply contact or an existing partnership."
                    ),
                    evidence=evidence,
                )
            )

    # --- Expert ⇄ station from verified, evidence-backed expertise only
    keyword_rows = db.session.execute(
        select(
            Broadcast.station_id,
            BroadcastKeyword.normalized_keyword,
            Broadcast.id,
            Broadcast.title,
            Broadcast.created_at,
        )
        .select_from(BroadcastKeyword)
        .join(Broadcast, BroadcastKeyword.broadcast_id == Broadcast.id)
        .where(Broadcast.visibility == "public")
        .order_by(Broadcast.created_at.desc(), Broadcast.id.asc())
    ).all()
    keyword_support: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for sid, nkw, bid, title, _created in keyword_rows:
        bucket = keyword_support[(sid, nkw)]
        if len(bucket) < 3:
            bucket.append((bid, title))

    expertise_rows = db.session.execute(
        select(PersonExpertise, Entity, Topic)
        .select_from(PersonExpertise)
        .join(Entity, PersonExpertise.person_id == Entity.id)
        .outerjoin(Topic, PersonExpertise.topic_id == Topic.id)
        .where(
            Entity.entity_type == "person",
            Entity.merged_into_id.is_(None),
            PersonExpertise.verification_status == "verified",
        )
    ).all()

    expert_groups: dict[tuple[str, str], dict] = {}

    def _expert_group(person: Entity, sid: str) -> dict:
        return expert_groups.setdefault(
            (person.id, sid),
            {
                "person": person,
                "expertise": {},
                "topics": {},
                "keywords": set(),
                "coverage": {},
            },
        )

    for pe, person, topic in expertise_rows:
        if pe.topic_id and topic is not None and topic.slug != "other":
            for sid, tmap in coverage.items():
                if pe.topic_id not in tmap:
                    continue
                group = _expert_group(person, sid)
                group["expertise"][pe.id] = pe
                group["topics"][topic.id] = f"{topic.name_en} ({topic.slug})"
                for bid, title, seg_id in topic_support.get((sid, topic.id), [])[:2]:
                    if bid not in group["coverage"]:
                        group["coverage"][bid] = (title, seg_id, pe)
        if pe.keyword:
            norm = normalize_text(pe.keyword)
            if not norm:
                continue
            matches: dict[str, list[tuple[str, str]]] = defaultdict(list)
            for (sid, nkw), bucket_list in keyword_support.items():
                if nkw == norm and sid in stations:
                    matches[sid].extend(bucket_list[:2])
            for sid, bucket_list in matches.items():
                group = _expert_group(person, sid)
                group["expertise"][pe.id] = pe
                group["keywords"].add(pe.keyword.strip())
                for bid, title in bucket_list:
                    if bid not in group["coverage"]:
                        group["coverage"][bid] = (title, None, pe)

    for (person_id, sid), group in sorted(
        expert_groups.items(),
        key=lambda pair: ((pair[1]["person"].canonical_name or "").casefold(), pair[0][0], pair[0][1]),
    ):
        person = group["person"]
        station = stations.get(sid)
        if station is None:
            continue
        topic_labels = [group["topics"][tid] for tid in sorted(group["topics"], key=lambda t: group["topics"][t])]
        keywords = sorted(group["keywords"], key=str.casefold)
        labels = topic_labels + keywords
        match_count = len(topic_labels) + len(keywords)
        coverage_count = len(group["coverage"])
        expertise_points = 4.0 * min(match_count, 3)
        coverage_points = 2.0 * min(coverage_count, 5)
        score = expertise_points + coverage_points
        if score < EXPERT_STATION_THRESHOLD:
            continue
        evidence = []
        for pe in sorted(group["expertise"].values(), key=lambda row: (row.created_at, row.id)):
            label = (
                topics_by_id[pe.topic_id].name_en
                if pe.topic_id and pe.topic_id in topics_by_id
                else (pe.keyword or "unspecified topic")
            )
            if pe.evidence_segment_id:
                broadcast_id, _title = _segment_context(pe.evidence_segment_id)
                evidence.append(
                    {
                        "broadcast_id": broadcast_id,
                        "transcript_segment_id": pe.evidence_segment_id,
                        "entity_id": person.id,
                        "evidence_type": "verified_expertise",
                        "weight": 4.0,
                        "note": f"Verified expertise in {label} backed by interview transcript segment.",
                    }
                )
            elif pe.source_id:
                source = db.session.get(DataSource, pe.source_id)
                source_name = source.name if source is not None else "registered public source"
                evidence.append(
                    {
                        "broadcast_id": None,
                        "transcript_segment_id": None,
                        "entity_id": person.id,
                        "evidence_type": "public_source",
                        "weight": 4.0,
                        "note": f"Verified expertise in {label} backed by registered public source '{source_name}'.",
                    }
                )
        coverage_items = sorted(
            group["coverage"].items(), key=lambda pair: (pair[1][0] or "", pair[0])
        )
        for bid, (title, seg_id, pe) in coverage_items[:5]:
            label = (
                topics_by_id[pe.topic_id].name_en
                if pe.topic_id and pe.topic_id in topics_by_id
                else (pe.keyword or "this topic")
            )
            evidence.append(
                {
                    "broadcast_id": bid,
                    "transcript_segment_id": seg_id,
                    "entity_id": person.id,
                    "evidence_type": "station_topic_coverage",
                    "weight": 2.0,
                    "note": f"{station.name} covered {label} in public broadcast '{title}'.",
                }
            )
        if not evidence:
            continue
        items.append(
            _empty_item(
                key=("expert_station", None, sid, person.id),
                rec_type="expert_station",
                source_station_id=None,
                target_station_id=sid,
                target_entity_id=person.id,
                title=f"Expert contributor for {station.name}: {person.canonical_name}",
                score=score,
                score_breakdown={
                    "weights": {"verified_expertise_match": 4.0, "station_coverage_broadcast": 2.0},
                    "expertise": (
                        [{"type": "topic", "label": label} for label in topic_labels]
                        + [{"type": "keyword", "label": label} for label in keywords]
                    ),
                    "coverage_broadcasts": coverage_count,
                    "components": {
                        "verified_expertise": round(expertise_points, 2),
                        "station_coverage": round(coverage_points, 2),
                    },
                    "total": round(score, 2),
                },
                rationale=(
                    f"{person.canonical_name} has verified, evidence-backed expertise in "
                    f"{', '.join(labels)}. {station.name} covered the same area in {coverage_count} "
                    "public broadcast(s). This is a rule-based suggestion from interview/public evidence; "
                    "confirm availability and expertise directly before contacting."
                ),
                evidence=evidence,
            )
        )

    items.sort(key=lambda item: (-item["score"], item["recommendation_type"], item["title"]))
    return items


def _rec_key(rec: CollaborationRecommendation) -> tuple:
    return (
        rec.recommendation_type,
        rec.source_station_id or None,
        rec.target_station_id or None,
        rec.target_entity_id or None,
    )


def _apply_item(rec: CollaborationRecommendation, item: dict, now, *, refresh: bool) -> None:
    rec.recommendation_type = item["recommendation_type"]
    rec.source_station_id = item["source_station_id"]
    rec.target_station_id = item["target_station_id"]
    rec.target_entity_id = item["target_entity_id"]
    rec.title = item["title"]
    rec.score = item["score"]
    rec.score_breakdown = item["score_breakdown"]
    rec.rationale = item["rationale"]
    rec.algorithm_version = ALGORITHM_VERSION
    rec.generated_at = now
    rec.expires_at = now + timedelta(days=30)
    if not refresh:
        rec.status = "suggested"
        rec.reviewed_by = None
        rec.reviewed_at = None
        rec.review_note = None
    if rec.evidence:
        rec.evidence.clear()
    for ev in item["evidence"]:
        rec.evidence.append(
            RecommendationEvidence(
                broadcast_id=ev["broadcast_id"],
                transcript_segment_id=ev["transcript_segment_id"],
                entity_id=ev["entity_id"],
                evidence_type=ev["evidence_type"],
                weight=ev["weight"],
                note=ev["note"],
            )
        )


def generate_recommendations(*, commit: bool = True) -> dict:
    """Upsert deterministic suggestions while preserving reviewed/accepted/dismissed ones."""
    now = utcnow()
    items = _compute_recommendations()
    existing = list(
        db.session.scalars(
            select(CollaborationRecommendation).options(selectinload(CollaborationRecommendation.evidence))
        )
    )
    existing_map: dict[tuple, CollaborationRecommendation] = {}
    for rec in existing:
        existing_map.setdefault(_rec_key(rec), rec)

    computed_keys = set()
    created = updated = skipped_locked = 0
    for item in items:
        key = item["key"]
        computed_keys.add(key)
        rec = existing_map.get(key)
        if rec is None:
            rec = CollaborationRecommendation(
                algorithm_version=ALGORITHM_VERSION,
                status="suggested",
                generated_at=now,
            )
            _apply_item(rec, item, now, refresh=False)
            db.session.add(rec)
            existing_map[key] = rec
            created += 1
        elif rec.status != "suggested":
            # Human workflow decisions are never overwritten by a re-run.
            skipped_locked += 1
        else:
            _apply_item(rec, item, now, refresh=True)
            updated += 1

    removed = 0
    for key, rec in existing_map.items():
        if key not in computed_keys and rec.status == "suggested":
            db.session.delete(rec)
            removed += 1

    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return {
        "created": created,
        "updated": updated,
        "removed": removed,
        "skipped_reviewed": skipped_locked,
        "generated": len(items),
        "algorithm_version": ALGORITHM_VERSION,
        "scope": "public_broadcasts_only",
        "disclaimer": DISCLAIMER,
        "generated_at": now.isoformat(),
    }


# ---------------------------------------------------------------------------
# Recommendation serialization and workflow
# ---------------------------------------------------------------------------


def _broadcast_access_checker(user: User | None):
    condition = _broadcast_access_filter(user)
    cache: dict[str, bool] = {}

    def is_accessible(broadcast_id: str) -> bool:
        if condition is None:
            return True
        if broadcast_id in cache:
            return cache[broadcast_id]
        row = db.session.scalar(select(Broadcast.id).where(Broadcast.id == broadcast_id, condition))
        cache[broadcast_id] = row is not None
        return cache[broadcast_id]

    return is_accessible


def serialize_recommendation(rec: CollaborationRecommendation, user: User | None, *, access_checker=None) -> dict | None:
    checker = access_checker or _broadcast_access_checker(user)
    all_evidence = list(rec.evidence)
    evidence = [
        ev for ev in all_evidence if ev.broadcast_id is None or checker(ev.broadcast_id)
    ]
    if not evidence:
        # Hide evidence-free suggestions and suggestions whose evidence is inaccessible.
        return None
    return {
        "id": rec.id,
        "recommendation_type": rec.recommendation_type,
        "title": rec.title,
        "score": rec.score,
        "score_breakdown": rec.score_breakdown or {},
        "rationale": rec.rationale,
        "algorithm_version": rec.algorithm_version,
        "status": rec.status,
        "source_station": _station_brief(rec.source_station),
        "target_station": _station_brief(rec.target_station),
        "target_entity": _entity_brief(rec.target_entity),
        "generated_at": _iso(rec.generated_at),
        "expires_at": _iso(rec.expires_at),
        "reviewed_by": rec.reviewed_by,
        "reviewed_at": _iso(rec.reviewed_at),
        "review_note": rec.review_note,
        "evidence": [
            {
                "id": ev.id,
                "broadcast_id": ev.broadcast_id,
                "broadcast_title": ev.broadcast.title if ev.broadcast is not None else None,
                "transcript_segment_id": ev.transcript_segment_id,
                "entity_id": ev.entity_id,
                "evidence_type": ev.evidence_type,
                "weight": ev.weight,
                "note": ev.note,
            }
            for ev in evidence
        ],
        "disclaimer": DISCLAIMER,
    }


def _recommendation_query():
    return select(CollaborationRecommendation).options(
        selectinload(CollaborationRecommendation.evidence).selectinload(RecommendationEvidence.broadcast),
        selectinload(CollaborationRecommendation.source_station),
        selectinload(CollaborationRecommendation.target_station),
        selectinload(CollaborationRecommendation.target_entity),
    )


def list_recommendations(
    user: User | None,
    *,
    status: str | None = None,
    recommendation_type: str | None = None,
    station_id: str | None = None,
    entity_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict], int]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    q = _recommendation_query()
    if status:
        if status not in RECOMMENDATION_STATUSES:
            raise ValidationError("Invalid recommendation status filter.")
        q = q.where(CollaborationRecommendation.status == status)
    if recommendation_type:
        if recommendation_type not in RECOMMENDATION_TYPES:
            raise ValidationError("Invalid recommendation_type filter.")
        q = q.where(CollaborationRecommendation.recommendation_type == recommendation_type)
    if station_id:
        q = q.where(
            or_(
                CollaborationRecommendation.source_station_id == station_id,
                CollaborationRecommendation.target_station_id == station_id,
            )
        )
    if entity_id:
        q = q.where(CollaborationRecommendation.target_entity_id == entity_id)
    q = q.order_by(
        CollaborationRecommendation.score.desc(),
        CollaborationRecommendation.created_at.desc(),
        CollaborationRecommendation.id.asc(),
    )
    checker = _broadcast_access_checker(user)
    rows = []
    for rec in db.session.scalars(q):
        serialized = serialize_recommendation(rec, user, access_checker=checker)
        if serialized is not None:
            rows.append(serialized)
    total = len(rows)
    return rows[offset : offset + limit], total


def get_recommendation_for_user(recommendation_id: str, user: User | None) -> dict:
    rec = db.session.scalar(
        _recommendation_query().where(CollaborationRecommendation.id == recommendation_id)
    )
    if rec is None:
        raise NotFoundError("Recommendation not found.")
    serialized = serialize_recommendation(rec, user)
    if serialized is None:
        raise NotFoundError("Recommendation not found.")
    return serialized


def review_recommendation(
    recommendation_id: str, user: User, payload: RecommendationReviewIn
) -> CollaborationRecommendation:
    rec = db.session.scalar(
        _recommendation_query().where(CollaborationRecommendation.id == recommendation_id)
    )
    if rec is None:
        raise NotFoundError("Recommendation not found.")
    target = payload.status
    current = rec.status
    if target == current:
        raise ConflictError(f"Recommendation is already {current}.")
    if target not in ALLOWED_REVIEW_TRANSITIONS.get(current, set()):
        raise ConflictError(f"Cannot move recommendation from {current} to {target}.")
    rec.status = target
    rec.reviewed_by = user.id
    rec.reviewed_at = utcnow()
    if payload.review_note is not None:
        note = payload.review_note.strip()
        rec.review_note = note[:1000] or None
    db.session.flush()
    return rec


# ---------------------------------------------------------------------------
# Confirmed (separate) collaborations
# ---------------------------------------------------------------------------


def _validate_collaboration(
    *,
    collaboration_type: str,
    station: Station,
    partner_station: Station | None,
    partner_entity: Entity | None,
    started_at,
    ended_at,
    source_id: str | None,
    evidence_url: str | None,
    verification_status: str,
) -> None:
    if collaboration_type not in COLLABORATION_TYPES:
        raise ValidationError("Invalid collaboration_type.")
    if collaboration_type not in {"station_station", "programme", "other"} and partner_station is not None:
        raise ValidationError(
            "partner_station_id is only valid for station_station, programme or other collaborations."
        )
    if collaboration_type == "station_station" and partner_station is None:
        raise ValidationError("station_station collaborations require partner_station_id.")
    if partner_station is not None:
        if partner_station.id == station.id:
            raise ValidationError("partner_station_id must differ from station_id.")
        if partner_entity is not None:
            raise ValidationError("Provide exactly one partner: partner_station_id or partner_entity_id.")
    elif partner_entity is not None:
        if partner_entity.merged_into_id is not None:
            raise ValidationError("partner_entity_id refers to a merged entity.")
        expected = {
            "station_org": "organization",
            "expert_station": "person",
            "brand_station": "brand",
        }.get(collaboration_type)
        if expected and partner_entity.entity_type != expected:
            raise ValidationError(
                f"{collaboration_type} collaborations require a {expected} partner entity."
            )
    else:
        raise ValidationError("Provide exactly one partner: partner_station_id or partner_entity_id.")
    if started_at is not None and ended_at is not None and ended_at < started_at:
        raise ValidationError("ended_at cannot be before started_at.")
    if source_id:
        if db.session.get(DataSource, source_id) is None:
            raise ValidationError("Unknown source_id.")
    if verification_status == "verified" and not (source_id or evidence_url):
        raise ValidationError("Verified collaborations require source_id or evidence_url evidence.")
    if station is None:
        raise ValidationError("Unknown station_id.")


def _collaboration_loading_query():
    return select(Collaboration).options(
        selectinload(Collaboration.station),
        selectinload(Collaboration.partner_station),
        selectinload(Collaboration.partner_entity),
    )


def serialize_collaboration(collab: Collaboration) -> dict:
    return {
        "id": collab.id,
        "collaboration_type": collab.collaboration_type,
        "title": collab.title,
        "description": collab.description,
        "status": collab.status,
        "station": _station_brief(collab.station),
        "partner_station": _station_brief(collab.partner_station),
        "partner_entity": _entity_brief(collab.partner_entity),
        "started_at": collab.started_at.isoformat() if collab.started_at else None,
        "ended_at": collab.ended_at.isoformat() if collab.ended_at else None,
        "source_id": collab.source_id,
        "evidence_url": collab.evidence_url,
        "verification_status": collab.verification_status,
        "created_by": collab.created_by,
        "created_at": _iso(collab.created_at),
        "updated_at": _iso(collab.updated_at),
    }


def list_collaborations(
    *,
    status: str | None = None,
    station_id: str | None = None,
    collaboration_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[Collaboration], int]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    base = select(Collaboration)
    count_q = select(func.count(Collaboration.id))
    filters = []
    if status:
        if status not in COLLABORATION_STATUSES:
            raise ValidationError("Invalid collaboration status filter.")
        filters.append(Collaboration.status == status)
    if collaboration_type:
        if collaboration_type not in COLLABORATION_TYPES:
            raise ValidationError("Invalid collaboration_type filter.")
        filters.append(Collaboration.collaboration_type == collaboration_type)
    if station_id:
        filters.append(
            or_(Collaboration.station_id == station_id, Collaboration.partner_station_id == station_id)
        )
    for f in filters:
        base = base.where(f)
        count_q = count_q.where(f)
    total = int(db.session.scalar(count_q) or 0)
    rows = list(
        db.session.scalars(
            base.options(
                selectinload(Collaboration.station),
                selectinload(Collaboration.partner_station),
                selectinload(Collaboration.partner_entity),
            )
            .order_by(Collaboration.created_at.desc(), Collaboration.title.asc())
            .limit(limit)
            .offset(offset)
        )
    )
    return rows, total


def get_collaboration(collaboration_id: str) -> Collaboration:
    collab = db.session.scalar(
        _collaboration_loading_query().where(Collaboration.id == collaboration_id)
    )
    if collab is None:
        raise NotFoundError("Collaboration not found.")
    return collab


def create_collaboration(payload: CollaborationCreateIn, actor: User) -> Collaboration:
    title = (payload.title or "").strip()
    if not title:
        raise ValidationError("title cannot be blank.")
    station = db.session.get(Station, payload.station_id)
    if station is None:
        raise ValidationError("Unknown station_id.")
    partner_station = (
        db.session.get(Station, payload.partner_station_id) if payload.partner_station_id else None
    )
    if payload.partner_station_id and partner_station is None:
        raise ValidationError("Unknown partner_station_id.")
    partner_entity = (
        db.session.get(Entity, payload.partner_entity_id) if payload.partner_entity_id else None
    )
    if payload.partner_entity_id and partner_entity is None:
        raise ValidationError("Unknown partner_entity_id.")
    _validate_collaboration(
        collaboration_type=payload.collaboration_type,
        station=station,
        partner_station=partner_station,
        partner_entity=partner_entity,
        started_at=payload.started_at,
        ended_at=payload.ended_at,
        source_id=payload.source_id,
        evidence_url=payload.evidence_url,
        verification_status=payload.verification_status,
    )
    collab = Collaboration(
        collaboration_type=payload.collaboration_type,
        station_id=station.id,
        partner_station_id=partner_station.id if partner_station is not None else None,
        partner_entity_id=partner_entity.id if partner_entity is not None else None,
        title=title[:300],
        description=(payload.description or "").strip() or None,
        status=payload.status,
        started_at=payload.started_at,
        ended_at=payload.ended_at,
        source_id=payload.source_id or None,
        evidence_url=payload.evidence_url,
        verification_status=payload.verification_status,
        created_by=actor.id,
    )
    db.session.add(collab)
    db.session.flush()
    return collab


def update_collaboration(
    collab: Collaboration, payload: CollaborationUpdateIn, actor: User
) -> Collaboration:
    changes = payload.model_dump(exclude_unset=True)
    if "title" in changes:
        if changes["title"] is None or not str(changes["title"]).strip():
            raise ValidationError("title cannot be blank.")
        collab.title = str(changes["title"]).strip()[:300]
    if "description" in changes:
        collab.description = (changes["description"] or "").strip() or None
    if "status" in changes:
        if changes["status"] is None:
            raise ValidationError("status cannot be null.")
        collab.status = changes["status"]
    if "started_at" in changes:
        collab.started_at = changes["started_at"]
    if "ended_at" in changes:
        collab.ended_at = changes["ended_at"]
    if "source_id" in changes:
        collab.source_id = changes["source_id"] or None
    if "evidence_url" in changes:
        collab.evidence_url = changes["evidence_url"]
    if "verification_status" in changes:
        if changes["verification_status"] is None:
            raise ValidationError("verification_status cannot be null.")
        collab.verification_status = changes["verification_status"]
    station = db.session.get(Station, collab.station_id)
    partner_station = (
        db.session.get(Station, collab.partner_station_id) if collab.partner_station_id else None
    )
    partner_entity = (
        db.session.get(Entity, collab.partner_entity_id) if collab.partner_entity_id else None
    )
    _validate_collaboration(
        collaboration_type=collab.collaboration_type,
        station=station,
        partner_station=partner_station,
        partner_entity=partner_entity,
        started_at=collab.started_at,
        ended_at=collab.ended_at,
        source_id=collab.source_id,
        evidence_url=collab.evidence_url,
        verification_status=collab.verification_status,
    )
    db.session.flush()
    return collab


# ---------------------------------------------------------------------------
# Participants and evidence-backed expertise
# ---------------------------------------------------------------------------


def add_participant(broadcast: Broadcast, payload: ParticipantCreateIn, actor: User) -> BroadcastParticipant:
    person = db.session.get(Entity, payload.person_id)
    if person is None or person.merged_into_id is not None or person.entity_type != "person":
        raise ValidationError("person_id must reference an existing person entity.")
    if not payload.evidence_segment_id and not payload.source_id:
        raise ValidationError("A participant requires evidence_segment_id or source_id.")
    if payload.evidence_segment_id:
        segment = db.session.get(TranscriptSegment, payload.evidence_segment_id)
        if segment is None:
            raise ValidationError("Unknown evidence_segment_id.")
        transcript = db.session.get(Transcript, segment.transcript_id)
        if transcript is None or transcript.broadcast_id != broadcast.id:
            raise ValidationError("evidence_segment_id does not belong to this broadcast.")
    if payload.source_id and db.session.get(DataSource, payload.source_id) is None:
        raise ValidationError("Unknown source_id.")
    existing = db.session.scalar(
        select(BroadcastParticipant).where(
            BroadcastParticipant.broadcast_id == broadcast.id,
            BroadcastParticipant.person_id == person.id,
            BroadcastParticipant.role == payload.role,
        )
    )
    if existing is not None:
        raise ConflictError("Participant with this role is already recorded for the broadcast.")
    participant = BroadcastParticipant(
        broadcast_id=broadcast.id,
        person_id=person.id,
        role=payload.role,
        evidence_segment_id=payload.evidence_segment_id or None,
        source_id=payload.source_id or None,
        verification_status="verified",
        confidence=payload.confidence if payload.confidence is not None else 0.95,
    )
    db.session.add(participant)
    db.session.flush()
    return participant


def serialize_participant(participant: BroadcastParticipant) -> dict:
    return {
        "id": participant.id,
        "broadcast_id": participant.broadcast_id,
        "person": _entity_brief(participant.person),
        "role": participant.role,
        "evidence_segment_id": participant.evidence_segment_id,
        "source_id": participant.source_id,
        "verification_status": participant.verification_status,
        "confidence": participant.confidence,
        "created_at": _iso(participant.created_at),
    }


def add_expertise(person: Entity, payload: ExpertiseCreateIn, actor: User) -> PersonExpertise:
    if person.merged_into_id is not None or person.entity_type != "person":
        raise ValidationError("Expertise can only be recorded for a person entity.")
    topic = None
    if payload.topic_slug:
        topic = db.session.scalar(select(Topic).where(Topic.slug == payload.topic_slug))
        if topic is None:
            raise ValidationError("Unknown topic_slug.")
    keyword = (payload.keyword or "").strip() or None
    if topic is None and keyword is None:
        raise ValidationError("Provide topic_slug or keyword.")
    if keyword:
        keyword = keyword[:160]

    segment_id = None
    source_id = None
    if payload.source_id:
        source = db.session.get(DataSource, payload.source_id)
        if source is None:
            raise ValidationError("Unknown source_id.")
        source_id = source.id
    elif payload.broadcast_id or payload.evidence_segment_id:
        if not (payload.broadcast_id and payload.evidence_segment_id):
            raise ValidationError(
                "Interview evidence requires both broadcast_id and evidence_segment_id, or a public source_id."
            )
        broadcast = db.session.get(Broadcast, payload.broadcast_id)
        if broadcast is None:
            raise ValidationError("Unknown broadcast_id.")
        segment = db.session.get(TranscriptSegment, payload.evidence_segment_id)
        if segment is None:
            raise ValidationError("Unknown evidence_segment_id.")
        transcript = db.session.get(Transcript, segment.transcript_id)
        if transcript is None or transcript.broadcast_id != broadcast.id:
            raise ValidationError("evidence_segment_id does not belong to that broadcast.")
        participant = db.session.scalar(
            select(BroadcastParticipant).where(
                BroadcastParticipant.broadcast_id == broadcast.id,
                BroadcastParticipant.person_id == person.id,
                BroadcastParticipant.role.in_(INTERVIEW_ROLES),
            )
        )
        if participant is None:
            raise ValidationError(
                "Interview evidence requires the person to be recorded as a guest, interviewee or expert participant in that broadcast."
            )
        segment_id = segment.id
    else:
        raise ValidationError(
            "Expertise requires interview evidence (broadcast_id + evidence_segment_id) or a public source_id."
        )

    duplicate_q = select(PersonExpertise).where(
        PersonExpertise.person_id == person.id,
        PersonExpertise.topic_id == (topic.id if topic is not None else None),
        PersonExpertise.keyword == keyword,
        PersonExpertise.evidence_segment_id == segment_id,
        PersonExpertise.source_id == source_id,
    )
    if db.session.scalar(duplicate_q) is not None:
        raise ConflictError("Expertise with this evidence is already recorded.")
    expertise = PersonExpertise(
        person_id=person.id,
        topic_id=topic.id if topic is not None else None,
        keyword=keyword,
        evidence_segment_id=segment_id,
        source_id=source_id,
        verification_status="verified",
        confidence=payload.confidence if payload.confidence is not None else 0.95,
    )
    db.session.add(expertise)
    db.session.flush()
    return expertise


def _expertise_evidence(pe: PersonExpertise, user: User | None) -> dict | None:
    if pe.evidence_segment_id:
        row = db.session.execute(
            select(Broadcast, TranscriptSegment)
            .select_from(TranscriptSegment)
            .join(Transcript, TranscriptSegment.transcript_id == Transcript.id)
            .join(Broadcast, Transcript.broadcast_id == Broadcast.id)
            .where(TranscriptSegment.id == pe.evidence_segment_id)
        ).first()
        if row is None:
            return None
        broadcast, segment = row
        if not _is_broadcast_accessible(broadcast, user):
            return None
        return {
            "type": "interview_segment",
            "broadcast_id": broadcast.id,
            "broadcast_title": broadcast.title,
            "segment_id": segment.id,
            "segment_start_ms": segment.start_ms,
            "source_id": None,
            "source_name": None,
            "source_url": None,
        }
    if pe.source_id:
        source = db.session.get(DataSource, pe.source_id)
        if source is None:
            return None
        return {
            "type": "public_source",
            "broadcast_id": None,
            "broadcast_title": None,
            "segment_id": None,
            "segment_start_ms": None,
            "source_id": source.id,
            "source_name": source.name,
            "source_url": source.url,
        }
    return None


def serialize_expertise(pe: PersonExpertise, user: User | None, *, evidence: dict | None = None) -> dict | None:
    ev = evidence if evidence is not None else _expertise_evidence(pe, user)
    if ev is None:
        return None
    return {
        "id": pe.id,
        "person_id": pe.person_id,
        "topic": _topic_brief(pe.topic),
        "keyword": pe.keyword,
        "verification_status": pe.verification_status,
        "confidence": pe.confidence,
        "created_at": _iso(pe.created_at),
        "evidence": ev,
    }


def list_experts(
    user: User | None,
    *,
    topic: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[dict], int]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    query = (
        select(PersonExpertise, Entity)
        .select_from(PersonExpertise)
        .join(Entity, PersonExpertise.person_id == Entity.id)
        .outerjoin(Topic, PersonExpertise.topic_id == Topic.id)
        .options(selectinload(PersonExpertise.topic), selectinload(PersonExpertise.person))
        .where(
            Entity.entity_type == "person",
            Entity.merged_into_id.is_(None),
            PersonExpertise.verification_status == "verified",
        )
        .order_by(Entity.canonical_name.asc(), PersonExpertise.created_at.asc(), PersonExpertise.id.asc())
    )
    if topic:
        query = query.where(Topic.slug == topic)
    if q:
        pattern = f"%{q.strip()}%"
        query = query.where(
            or_(
                Entity.canonical_name.ilike(pattern),
                Entity.name_ar.ilike(pattern),
                Entity.name_fr.ilike(pattern),
                Entity.aliases.any(EntityAlias.alias.ilike(pattern)),
            )
        )
    grouped: dict[str, dict] = {}
    for pe, person in db.session.execute(query).all():
        evidence = _expertise_evidence(pe, user)
        if evidence is None:
            continue
        entry = grouped.setdefault(
            person.id,
            {
                "id": person.id,
                "canonical_name": person.canonical_name,
                "name_ar": person.name_ar,
                "name_fr": person.name_fr,
                "country_code": person.country_code,
                "website_url": person.website_url,
                "description": person.description,
                "entity_type": "person",
                "verification_status": person.verification_status,
                "expertise": [],
            },
        )
        entry["expertise"].append(serialize_expertise(pe, user, evidence=evidence))
    people = sorted(grouped.values(), key=lambda item: (item["canonical_name"].casefold(), item["id"]))
    total = len(people)
    return people[offset : offset + limit], total


# ---------------------------------------------------------------------------
# Evidence-backed entity relationships
# ---------------------------------------------------------------------------


def _relationship_query():
    return select(EntityRelationship).options(
        selectinload(EntityRelationship.source_entity),
        selectinload(EntityRelationship.target_entity),
        selectinload(EntityRelationship.evidence_broadcast),
        selectinload(EntityRelationship.source),
    )


def _relationship_visible(rel: EntityRelationship, user: User | None) -> bool:
    if rel.evidence_broadcast_id:
        broadcast = rel.evidence_broadcast
        if broadcast is None:
            broadcast = db.session.get(Broadcast, rel.evidence_broadcast_id)
        if broadcast is None or not _is_broadcast_accessible(broadcast, user):
            return False
    elif rel.evidence_segment_id:
        row = db.session.execute(
            select(Broadcast)
            .select_from(TranscriptSegment)
            .join(Transcript, TranscriptSegment.transcript_id == Transcript.id)
            .join(Broadcast, Transcript.broadcast_id == Broadcast.id)
            .where(TranscriptSegment.id == rel.evidence_segment_id)
        ).first()
        if row is None or not _is_broadcast_accessible(row[0], user):
            return False
    return bool(rel.evidence_broadcast_id or rel.evidence_segment_id or rel.source_id)


def serialize_relationship(
    rel: EntityRelationship, user: User | None, *, direction: str | None = None
) -> dict | None:
    if not _relationship_visible(rel, user):
        return None
    data = {
        "id": rel.id,
        "relationship_type": rel.relationship_type,
        "source_entity": _entity_brief(rel.source_entity),
        "target_entity": _entity_brief(rel.target_entity),
        "description": rel.description,
        "valid_from": rel.valid_from.isoformat() if rel.valid_from else None,
        "valid_to": rel.valid_to.isoformat() if rel.valid_to else None,
        "confidence": rel.confidence,
        "verification_status": rel.verification_status,
        "method": rel.method,
        "source_id": rel.source_id,
        "source_name": rel.source.name if rel.source is not None else None,
        "evidence_broadcast_id": rel.evidence_broadcast_id,
        "evidence_broadcast_title": (
            rel.evidence_broadcast.title if rel.evidence_broadcast is not None else None
        ),
        "evidence_segment_id": rel.evidence_segment_id,
        "created_by": rel.created_by,
        "created_at": _iso(rel.created_at),
    }
    if direction is not None:
        data["direction"] = direction
    return data


def list_relationships_for_entity(entity_id: str, user: User | None) -> list[dict]:
    rows = list(
        db.session.scalars(
            _relationship_query()
            .where(
                or_(
                    EntityRelationship.source_entity_id == entity_id,
                    EntityRelationship.target_entity_id == entity_id,
                )
            )
            .order_by(EntityRelationship.created_at.desc(), EntityRelationship.id.asc())
        )
    )
    result = []
    for rel in rows:
        direction = "outgoing" if rel.source_entity_id == entity_id else "incoming"
        serialized = serialize_relationship(rel, user, direction=direction)
        if serialized is not None:
            result.append(serialized)
    return result


def add_relationship(source: Entity, payload: RelationshipCreateIn, actor: User) -> EntityRelationship:
    if source.merged_into_id is not None:
        raise ValidationError("Source entity has been merged.")
    target = db.session.get(Entity, payload.target_entity_id)
    if target is None or target.merged_into_id is not None:
        raise ValidationError("Unknown target_entity_id.")
    if target.id == source.id:
        raise ValidationError("An entity cannot have a relationship with itself.")

    source_id = payload.source_id or None
    if source_id and db.session.get(DataSource, source_id) is None:
        raise ValidationError("Unknown source_id.")

    broadcast_id = payload.evidence_broadcast_id or None
    segment_id = payload.evidence_segment_id or None
    if segment_id:
        segment = db.session.get(TranscriptSegment, segment_id)
        if segment is None:
            raise ValidationError("Unknown evidence_segment_id.")
        transcript = db.session.get(Transcript, segment.transcript_id)
        if transcript is None:
            raise ValidationError("evidence_segment_id has no transcript.")
        if broadcast_id and broadcast_id != transcript.broadcast_id:
            raise ValidationError("evidence_segment_id does not belong to evidence_broadcast_id.")
        broadcast_id = transcript.broadcast_id
    if broadcast_id and db.session.get(Broadcast, broadcast_id) is None:
        raise ValidationError("Unknown evidence_broadcast_id.")
    if not (broadcast_id or segment_id or source_id):
        raise ValidationError(
            "A relationship requires evidence: evidence_broadcast_id, evidence_segment_id or source_id."
        )
    if payload.valid_from and payload.valid_to and payload.valid_to < payload.valid_from:
        raise ValidationError("valid_to cannot be before valid_from.")

    duplicate = db.session.scalar(
        select(EntityRelationship).where(
            EntityRelationship.source_entity_id == source.id,
            EntityRelationship.target_entity_id == target.id,
            EntityRelationship.relationship_type == payload.relationship_type,
            EntityRelationship.evidence_broadcast_id == broadcast_id,
            EntityRelationship.evidence_segment_id == segment_id,
            EntityRelationship.source_id == source_id,
        )
    )
    if duplicate is not None:
        raise ConflictError("This relationship with the same evidence is already recorded.")

    rel = EntityRelationship(
        source_entity_id=source.id,
        target_entity_id=target.id,
        relationship_type=payload.relationship_type,
        evidence_broadcast_id=broadcast_id,
        evidence_segment_id=segment_id,
        source_id=source_id,
        description=(payload.description or "").strip() or None,
        valid_from=payload.valid_from,
        valid_to=payload.valid_to,
        confidence=payload.confidence,
        verification_status=payload.verification_status,
        method="manual-v1",
        created_by=actor.id,
    )
    db.session.add(rel)
    db.session.flush()
    return rel


# ---------------------------------------------------------------------------
# Entity profile enrichment
# ---------------------------------------------------------------------------


def entity_profile_fields(entity: Entity, user: User | None) -> dict:
    condition = _broadcast_access_filter(user)

    topics_q = (
        select(
            Topic.id,
            Topic.slug,
            Topic.name_en,
            func.count(func.distinct(Broadcast.id)).label("broadcasts"),
        )
        .select_from(EntityMention)
        .join(Broadcast, EntityMention.broadcast_id == Broadcast.id)
        .join(BroadcastTopic, BroadcastTopic.broadcast_id == Broadcast.id)
        .join(Topic, BroadcastTopic.topic_id == Topic.id)
        .where(EntityMention.entity_id == entity.id, Topic.slug != "other")
        .group_by(Topic.id, Topic.slug, Topic.name_en)
        .order_by(func.count(func.distinct(Broadcast.id)).desc(), Topic.name_en.asc())
    )
    if condition is not None:
        topics_q = topics_q.where(condition)
    topics = [
        {"id": tid, "slug": slug, "name_en": name_en, "broadcast_count": int(count)}
        for tid, slug, name_en, count in db.session.execute(topics_q).all()
    ]

    other_mention = aliased(EntityMention)
    co_q = (
        select(
            Entity.id,
            Entity.canonical_name,
            Entity.entity_type,
            Entity.verification_status,
            func.count(func.distinct(Broadcast.id)).label("shared_broadcasts"),
            func.count(EntityMention.id).label("co_mentions"),
        )
        .select_from(EntityMention)
        .join(
            other_mention,
            and_(
                other_mention.broadcast_id == EntityMention.broadcast_id,
                other_mention.entity_id != EntityMention.entity_id,
                other_mention.entity_id.is_not(None),
            ),
        )
        .join(Entity, other_mention.entity_id == Entity.id)
        .join(Broadcast, EntityMention.broadcast_id == Broadcast.id)
        .where(EntityMention.entity_id == entity.id, Entity.merged_into_id.is_(None))
        .group_by(
            Entity.id,
            Entity.canonical_name,
            Entity.entity_type,
            Entity.verification_status,
        )
        .order_by(
            func.count(func.distinct(Broadcast.id)).desc(),
            Entity.canonical_name.asc(),
        )
        .limit(10)
    )
    if condition is not None:
        co_q = co_q.where(condition)
    co_mentions = [
        {
            "id": eid,
            "canonical_name": name,
            "entity_type": etype,
            "verification_status": ver,
            "shared_broadcasts": int(shared),
            "co_mentions": int(count),
        }
        for eid, name, etype, ver, shared, count in db.session.execute(co_q).all()
    ]

    expertise = []
    if entity.entity_type == "person":
        rows = db.session.scalars(
            select(PersonExpertise)
            .options(selectinload(PersonExpertise.topic))
            .where(
                PersonExpertise.person_id == entity.id,
                PersonExpertise.verification_status == "verified",
            )
            .order_by(PersonExpertise.created_at.asc(), PersonExpertise.id.asc())
        )
        for pe in rows:
            serialized = serialize_expertise(pe, user)
            if serialized is not None:
                expertise.append(serialized)

    collaborations = list(
        db.session.scalars(
            _collaboration_loading_query()
            .where(Collaboration.partner_entity_id == entity.id)
            .order_by(Collaboration.created_at.desc())
            .limit(20)
        )
    )
    recommendations, _total = list_recommendations(user, entity_id=entity.id, limit=20)
    relationships = list_relationships_for_entity(entity.id, user)

    return {
        "topics": topics,
        "co_mentioned_entities": co_mentions,
        "co_mention_method": "co-mention-v1",
        "expertise": expertise,
        "expertise_rule": EXPERTISE_RULE,
        "relationships": relationships,
        "collaborations": [serialize_collaboration(c) for c in collaborations],
        "recommendations": recommendations,
    }


# ---------------------------------------------------------------------------
# Relationship graph data
# ---------------------------------------------------------------------------


def graph_data(user: User | None, *, include_dismissed: bool = False) -> dict:
    condition = _broadcast_access_filter(user)
    nodes: dict[str, dict] = {}
    edges: list[dict] = []

    def add_node(node_id: str, node_type: str, label: str, **meta) -> None:
        if node_id not in nodes:
            nodes[node_id] = {"id": node_id, "type": node_type, "label": label, **meta}

    # Station → topic coverage edges from accessible broadcasts.
    topic_q = (
        select(
            Broadcast.station_id,
            Station.name,
            Station.slug,
            Topic.slug,
            Topic.name_en,
            func.count(func.distinct(Broadcast.id)).label("broadcasts"),
        )
        .select_from(BroadcastTopic)
        .join(Broadcast, BroadcastTopic.broadcast_id == Broadcast.id)
        .join(Topic, BroadcastTopic.topic_id == Topic.id)
        .join(Station, Broadcast.station_id == Station.id)
        .where(Topic.slug != "other")
        .group_by(Broadcast.station_id, Station.name, Station.slug, Topic.slug, Topic.name_en)
    )
    if condition is not None:
        topic_q = topic_q.where(condition)
    for sid, sname, sslug, tslug, tname, count in db.session.execute(topic_q).all():
        add_node(f"station:{sid}", "station", sname, station_slug=sslug)
        add_node(f"topic:{tslug}", "topic", tname, slug=tslug)
        edges.append(
            {
                "source": f"station:{sid}",
                "target": f"topic:{tslug}",
                "type": "topic_coverage",
                "label": f"covers · {int(count)} broadcast(s)",
                "weight": float(count),
                "method": "deterministic-v1",
                "verification_status": "auto_extracted",
            }
        )

    # Station → entity mention edges.
    mention_q = (
        select(
            Broadcast.station_id,
            Station.name,
            Station.slug,
            Entity.id,
            Entity.canonical_name,
            Entity.entity_type,
            Entity.verification_status,
            func.count(EntityMention.id).label("mentions"),
            func.count(func.distinct(Broadcast.id)).label("broadcasts"),
        )
        .select_from(EntityMention)
        .join(Broadcast, EntityMention.broadcast_id == Broadcast.id)
        .join(Station, Broadcast.station_id == Station.id)
        .join(Entity, EntityMention.entity_id == Entity.id)
        .where(Entity.merged_into_id.is_(None))
        .group_by(
            Broadcast.station_id,
            Station.name,
            Station.slug,
            Entity.id,
            Entity.canonical_name,
            Entity.entity_type,
            Entity.verification_status,
        )
    )
    if condition is not None:
        mention_q = mention_q.where(condition)
    for sid, sname, sslug, eid, ename, etype, ever, mentions, broadcasts in db.session.execute(mention_q).all():
        add_node(f"station:{sid}", "station", sname, station_slug=sslug)
        add_node(
            f"entity:{eid}",
            "entity",
            ename,
            entity_type=etype,
            verification_status=ever,
        )
        edges.append(
            {
                "source": f"station:{sid}",
                "target": f"entity:{eid}",
                "type": "entity_mention",
                "label": f"mentioned · {int(broadcasts)} broadcast(s) · auto-extracted",
                "weight": float(mentions),
                "mentions": int(mentions),
                "broadcasts": int(broadcasts),
                "method": "gazetteer-v1",
                "verification_status": "auto_extracted",
            }
        )

    # Evidence-backed entity relationships (recorded/curated edges).
    for rel in db.session.scalars(
        _relationship_query().order_by(EntityRelationship.created_at.desc(), EntityRelationship.id.asc())
    ):
        if serialize_relationship(rel, user) is None:
            continue
        if rel.source_entity is None or rel.target_entity is None:
            continue
        add_node(
            f"entity:{rel.source_entity.id}",
            "entity",
            rel.source_entity.canonical_name,
            entity_type=rel.source_entity.entity_type,
            verification_status=rel.source_entity.verification_status,
        )
        add_node(
            f"entity:{rel.target_entity.id}",
            "entity",
            rel.target_entity.canonical_name,
            entity_type=rel.target_entity.entity_type,
            verification_status=rel.target_entity.verification_status,
        )
        edges.append(
            {
                "source": f"entity:{rel.source_entity.id}",
                "target": f"entity:{rel.target_entity.id}",
                "type": "entity_relationship",
                "id": rel.id,
                "relationship_type": rel.relationship_type,
                "label": rel.relationship_type.replace("_", " "),
                "verification_status": rel.verification_status,
                "method": rel.method,
            }
        )

    # Recommendation edges (rule-based, unconfirmed).
    rec_q = _recommendation_query()
    if not include_dismissed:
        rec_q = rec_q.where(CollaborationRecommendation.status != "dismissed")
    rec_q = rec_q.order_by(CollaborationRecommendation.score.desc(), CollaborationRecommendation.id.asc())
    for rec in db.session.scalars(rec_q):
        if serialize_recommendation(rec, user) is None:
            continue
        if rec.source_station is not None:
            add_node(
                f"station:{rec.source_station.id}",
                "station",
                rec.source_station.name,
                station_slug=rec.source_station.slug,
            )
        if rec.target_station is not None:
            add_node(
                f"station:{rec.target_station.id}",
                "station",
                rec.target_station.name,
                station_slug=rec.target_station.slug,
            )
        if rec.target_entity is not None:
            add_node(
                f"entity:{rec.target_entity.id}",
                "entity",
                rec.target_entity.canonical_name,
                entity_type=rec.target_entity.entity_type,
                verification_status=rec.target_entity.verification_status,
            )
        if rec.recommendation_type == "station_org" and rec.source_station_id and rec.target_entity_id:
            source, target = f"station:{rec.source_station_id}", f"entity:{rec.target_entity_id}"
        elif rec.recommendation_type == "station_station" and rec.source_station_id and rec.target_station_id:
            source, target = f"station:{rec.source_station_id}", f"station:{rec.target_station_id}"
        elif rec.target_station_id and rec.target_entity_id:
            source, target = f"station:{rec.target_station_id}", f"entity:{rec.target_entity_id}"
        else:
            continue
        edges.append(
            {
                "source": source,
                "target": target,
                "type": "recommendation",
                "id": rec.id,
                "recommendation_type": rec.recommendation_type,
                "label": f"{rec.status} · score {rec.score:g}",
                "score": rec.score,
                "status": rec.status,
                "method": rec.algorithm_version,
                "verification_status": "suggested",
            }
        )

    # Confirmed / recorded collaboration edges.
    collab_q = _collaboration_loading_query().order_by(Collaboration.created_at.desc())
    for collab in db.session.scalars(collab_q):
        if collab.station is None:
            continue
        add_node(
            f"station:{collab.station.id}",
            "station",
            collab.station.name,
            station_slug=collab.station.slug,
        )
        if collab.partner_station is not None:
            add_node(
                f"station:{collab.partner_station.id}",
                "station",
                collab.partner_station.name,
                station_slug=collab.partner_station.slug,
            )
            target = f"station:{collab.partner_station.id}"
        elif collab.partner_entity is not None:
            add_node(
                f"entity:{collab.partner_entity.id}",
                "entity",
                collab.partner_entity.canonical_name,
                entity_type=collab.partner_entity.entity_type,
                verification_status=collab.partner_entity.verification_status,
            )
            target = f"entity:{collab.partner_entity.id}"
        else:
            continue
        edges.append(
            {
                "source": f"station:{collab.station.id}",
                "target": target,
                "type": "collaboration",
                "id": collab.id,
                "collaboration_type": collab.collaboration_type,
                "label": f"{collab.status} · {collab.verification_status}",
                "status": collab.status,
                "verification_status": collab.verification_status,
                "method": "recorded",
            }
        )

    edge_keys = set()
    unique_edges = []
    for edge in sorted(edges, key=lambda e: (e["type"], e["source"], e["target"], e.get("id", ""), e["label"])):
        key = (edge["type"], edge["source"], edge["target"], edge.get("id"))
        if key in edge_keys:
            continue
        edge_keys.add(key)
        unique_edges.append(edge)
    return {
        "nodes": sorted(nodes.values(), key=lambda n: (n["type"], n["label"].casefold(), n["id"])),
        "edges": unique_edges,
        "method": GRAPH_METHOD,
        "note": (
            "Edges come only from accessible broadcasts and saved records. Topic and mention "
            "edges are deterministic auto-extractions; entity relationships are curated with "
            "evidence; collaboration edges are recorded records; recommendation edges are "
            "unconfirmed rule-based suggestions. No audience statistics are included."
        ),
    }
