from __future__ import annotations

from conftest import login, station_id, submit_job, upload_audio

from app.extensions import db
from app.models import (
    Broadcast,
    BroadcastParticipant,
    Collaboration,
    CollaborationRecommendation,
    Entity,
    EntityMention,
    EntityRelationship,
    PersonExpertise,
    Transcript,
)
from app.services.worker import run_worker_once


FAKE_TEXT = (
    "La startup et l'economie numerique avancent en Tunisie. "
    "La HAICA et Radio Tunisienne discutent du projet startup et de l'economie numerique."
)


def _run_public_broadcast(app, client, station_slug="radio-nationale", idem="p6-job", text=FAKE_TEXT):
    login(client)  # regular user
    station = client.get(f"/api/v1/stations/{station_slug}").get_json()["data"]["id"]
    audio_id = upload_audio(client, station)
    response = submit_job(client, audio_id, station, idem=idem, visibility="public", options={"fake_text": text})
    assert response.status_code == 202, response.get_json()
    job = response.get_json()["data"]["job"]
    with app.app_context():
        result = run_worker_once("phase6-worker")
        assert result is not None and result["status"] == "completed"
        transcript = db.session.query(Transcript).filter_by(broadcast_id=job["broadcast_id"]).one()
        segment = transcript.segments[0]
        broadcast = db.session.get(Broadcast, job["broadcast_id"])
        assert broadcast.visibility == "public"
        return station, broadcast.id, transcript.id, segment.id


def _make_entity(app, name, entity_type, verification_status="source_reported"):
    with app.app_context():
        entity = Entity(canonical_name=name, entity_type=entity_type, verification_status=verification_status)
        db.session.add(entity)
        db.session.commit()
        return entity.id


def _entity_by_name(client, name):
    rows = client.get(f"/api/v1/entities?q={name}").get_json()["data"]
    return next(row for row in rows if row["canonical_name"] == name)


def test_phase6_recommendations_workflow_and_separation(app, client):
    station, broadcast_id, transcript_id, segment_id = _run_public_broadcast(app, client)

    with app.app_context():
        brand = Entity(canonical_name="Test Brand", entity_type="brand", verification_status="unverified")
        db.session.add(brand)
        db.session.flush()
        for _index in range(4):
            db.session.add(
                EntityMention(
                    entity_id=brand.id,
                    broadcast_id=broadcast_id,
                    transcript_segment_id=segment_id,
                    surface_text="Test Brand",
                    mention_type="incidental",
                    extraction_method="gazetteer-v1",
                    verification_status="auto_extracted",
                )
            )
        db.session.commit()
        brand_id = brand.id

    assert client.get("/api/v1/recommendations").get_json()["data"] == []
    assert client.post("/api/v1/recommendations/generate").status_code == 403

    login(client, "researcher@example.test", "research-pass-123")
    generated = client.post("/api/v1/recommendations/generate")
    assert generated.status_code == 200, generated.get_json()
    summary = generated.get_json()["data"]
    assert summary["algorithm_version"] == "collaboration-rules-v1"
    assert summary["scope"] == "public_broadcasts_only"
    assert summary["disclaimer"]
    assert summary["created"] >= 3 and summary["generated"] >= 3

    anonymous = app.test_client()
    listing = anonymous.get("/api/v1/recommendations")
    assert listing.status_code == 200
    payload = listing.get_json()
    assert payload["meta"]["disclaimer"]
    rows = payload["data"]
    types = {row["recommendation_type"] for row in rows}
    assert {"station_org", "brand_station"} <= types
    by_type = {}
    for row in rows:
        by_type.setdefault(row["recommendation_type"], []).append(row)
        assert row["status"] == "suggested"
        assert row["algorithm_version"] == "collaboration-rules-v1"
        assert row["disclaimer"]
        assert row["rationale"]
        assert row["evidence"]
        breakdown = row["score_breakdown"]
        assert breakdown["total"] == row["score"]
        assert breakdown["components"]
        assert sum(breakdown["components"].values()) == breakdown["total"]
        assert breakdown["weights"]
        assert all(ev["evidence_type"] for ev in row["evidence"])
        assert any(ev["broadcast_id"] == broadcast_id for ev in row["evidence"])

    station_org = next(r for r in by_type["station_org"] if r["target_entity"]["canonical_name"] == "HAICA")
    assert station_org["source_station"]["id"] == station
    assert station_org["source_station"]["id"] != station_org.get("target_station_id")
    assert station_org["score_breakdown"]["weights"] == {"mention": 1.0, "broadcast": 2.0, "topic": 1.0}
    assert station_org["score_breakdown"]["topic_slugs"]
    assert any(ev["evidence_type"] == "entity_mention" for ev in station_org["evidence"])

    brand_rec = next(r for r in by_type["brand_station"] if r["target_entity"]["id"] == brand_id)
    assert brand_rec["target_station"]["id"] == station
    assert brand_rec["score"] >= 6
    assert brand_rec["rationale"].lower().find("not a confirmed partnership") >= 0

    # No audience statistics or invented reach data anywhere in the response.
    serialized = str(payload).lower()
    for forbidden in ("audience", "listener", "reach", "rating", "market share"):
        assert forbidden not in serialized

    # Review workflow and transitions.
    rec_id = station_org["id"]
    reviewed = client.patch(
        f"/api/v1/recommendations/{rec_id}",
        json={"status": "reviewed", "review_note": "Checked public evidence."},
    )
    assert reviewed.status_code == 200, reviewed.get_json()
    assert reviewed.get_json()["data"]["status"] == "reviewed"
    assert reviewed.get_json()["data"]["reviewed_by"]
    assert "never creates a confirmed collaboration" in reviewed.get_json()["data"]["workflow_note"]

    accepted = client.patch(f"/api/v1/recommendations/{rec_id}", json={"status": "accepted"})
    assert accepted.status_code == 200
    assert accepted.get_json()["data"]["status"] == "accepted"

    # Accepting a recommendation never creates a collaboration row.
    assert client.get("/api/v1/collaborations").get_json()["data"] == []
    with app.app_context():
        assert db.session.query(Collaboration).count() == 0

    illegal = client.patch(f"/api/v1/recommendations/{rec_id}", json={"status": "dismissed"})
    assert illegal.status_code == 409
    same = client.patch(f"/api/v1/recommendations/{rec_id}", json={"status": "accepted"})
    assert same.status_code == 409

    # Regeneration preserves human review state.
    regen = client.post("/api/v1/recommendations/generate")
    assert regen.status_code == 200, regen.get_json()
    assert regen.get_json()["data"]["skipped_reviewed"] >= 1
    detail = anonymous.get(f"/api/v1/recommendations/{rec_id}").get_json()["data"]
    assert detail["status"] == "accepted" and detail["review_note"] == "Checked public evidence."

    # Reopen then dismiss, and verify dismissal survives a re-run.
    assert client.patch(f"/api/v1/recommendations/{rec_id}", json={"status": "reviewed"}).status_code == 200
    dismissed = client.patch(f"/api/v1/recommendations/{rec_id}", json={"status": "dismissed"})
    assert dismissed.status_code == 200
    client.post("/api/v1/recommendations/generate")
    assert anonymous.get(f"/api/v1/recommendations/{rec_id}").get_json()["data"]["status"] == "dismissed"
    assert len(client.get("/api/v1/recommendations?status=dismissed").get_json()["data"]) >= 1
    assert client.get("/api/v1/recommendations?status=bogus").status_code == 422

    # Regular users cannot review or filter invalid types.
    login(client)
    assert client.patch(f"/api/v1/recommendations/{rec_id}", json={"status": "reviewed"}).status_code == 403
    assert client.post("/api/v1/recommendations/generate").status_code == 403


def test_phase6_experts_require_interview_or_public_evidence(app, client):
    station, broadcast_id, transcript_id, segment_id = _run_public_broadcast(app, client)
    person_id = _make_entity(app, "Amel Test", "person")
    source_expert_id = _make_entity(app, "Source Expert", "person")
    incidental_id = _make_entity(app, "Mention Only", "person")
    with app.app_context():
        db.session.add(
            EntityMention(
                entity_id=incidental_id,
                broadcast_id=broadcast_id,
                transcript_segment_id=segment_id,
                surface_text="Mention Only",
                mention_type="incidental",
                extraction_method="gazetteer-v1",
            )
        )
        db.session.commit()

    anonymous = app.test_client()
    empty = anonymous.get("/api/v1/experts")
    assert empty.status_code == 200
    assert empty.get_json()["data"] == []
    assert empty.get_json()["meta"]["evidence_rule"]

    # Regular users cannot curate participants or expertise.
    login(client)
    denied = client.post(
        f"/api/v1/entities/{person_id}/expertise",
        json={"topic_slug": "economy-finance", "source_id": client.get("/api/v1/sources").get_json()["data"][0]["id"]},
    )
    assert denied.status_code == 403

    login(client, "researcher@example.test", "research-pass-123")
    sources = client.get("/api/v1/sources").get_json()["data"]
    source_id = sources[0]["id"]

    # Incidental mentions are not participants and cannot become experts.
    no_participant = client.post(
        f"/api/v1/entities/{incidental_id}/expertise",
        json={"topic_slug": "economy-finance", "broadcast_id": broadcast_id, "evidence_segment_id": segment_id},
    )
    assert no_participant.status_code == 422
    person_no_interview = client.post(
        f"/api/v1/entities/{person_id}/expertise",
        json={"topic_slug": "economy-finance", "broadcast_id": broadcast_id, "evidence_segment_id": segment_id},
    )
    assert person_no_interview.status_code == 422

    participant = client.post(
        f"/api/v1/broadcasts/{broadcast_id}/participants",
        json={"person_id": person_id, "role": "guest", "evidence_segment_id": segment_id},
    )
    assert participant.status_code == 201, participant.get_json()
    participant_data = participant.get_json()["data"]
    assert participant_data["role"] == "guest" and participant_data["verification_status"] == "verified"
    assert client.post(
        f"/api/v1/broadcasts/{broadcast_id}/participants",
        json={"person_id": person_id, "role": "guest", "evidence_segment_id": segment_id},
    ).status_code == 409

    interview = client.post(
        f"/api/v1/entities/{person_id}/expertise",
        json={"topic_slug": "economy-finance", "broadcast_id": broadcast_id, "evidence_segment_id": segment_id},
    )
    assert interview.status_code == 201, interview.get_json()
    interview_data = interview.get_json()["data"]
    assert interview_data["verification_status"] == "verified"
    assert interview_data["evidence"]["type"] == "interview_segment"
    assert interview_data["evidence"]["broadcast_id"] == broadcast_id
    assert interview_data["evidence"]["segment_id"] == segment_id
    assert client.post(
        f"/api/v1/entities/{person_id}/expertise",
        json={"topic_slug": "economy-finance", "broadcast_id": broadcast_id, "evidence_segment_id": segment_id},
    ).status_code == 409

    public_source = client.post(
        f"/api/v1/entities/{source_expert_id}/expertise",
        json={"topic_slug": "health", "source_id": source_id},
    )
    assert public_source.status_code == 201, public_source.get_json()
    assert public_source.get_json()["data"]["evidence"]["type"] == "public_source"
    assert public_source.get_json()["data"]["evidence"]["source_id"] == source_id

    keyword_only = client.post(
        f"/api/v1/entities/{person_id}/expertise",
        json={"keyword": "economie numerique", "broadcast_id": broadcast_id, "evidence_segment_id": segment_id},
    )
    assert keyword_only.status_code == 201, keyword_only.get_json()
    assert client.post(
        f"/api/v1/entities/{person_id}/expertise",
        json={"broadcast_id": broadcast_id, "evidence_segment_id": segment_id},
    ).status_code == 422
    assert client.post(
        f"/api/v1/broadcasts/{broadcast_id}/participants",
        json={"person_id": incidental_id, "role": "guest"},
    ).status_code == 422

    experts = anonymous.get("/api/v1/experts")
    assert experts.status_code == 200
    rows = experts.get_json()["data"]
    names = {row["canonical_name"] for row in rows}
    assert names == {"Amel Test", "Source Expert"}
    assert "Mention Only" not in names
    amel = next(row for row in rows if row["canonical_name"] == "Amel Test")
    assert len(amel["expertise"]) == 2
    assert {item["evidence"]["type"] for item in amel["expertise"]} == {"interview_segment"}
    assert all(item["verification_status"] == "verified" for item in amel["expertise"])
    source_expert = next(row for row in rows if row["canonical_name"] == "Source Expert")
    assert source_expert["expertise"][0]["evidence"]["type"] == "public_source"
    assert "audience" not in str(rows).lower()
    assert len(anonymous.get("/api/v1/experts?topic=economy-finance").get_json()["data"]) == 1
    assert anonymous.get("/api/v1/experts?q=amel").get_json()["data"][0]["canonical_name"] == "Amel Test"
    assert anonymous.get("/api/v1/experts?q=nobody").get_json()["data"] == []

    # Expert recommendation only uses verified expertise and accessible evidence.
    login(client, "researcher@example.test", "research-pass-123")
    assert client.post("/api/v1/recommendations/generate").status_code == 200
    expert_recs = anonymous.get("/api/v1/recommendations?type=expert_station").get_json()["data"]
    amel_rec = next(r for r in expert_recs if r["target_entity"]["id"] == person_id)
    assert amel_rec["target_station"]["id"] == station
    assert amel_rec["score"] >= 6
    assert amel_rec["score_breakdown"]["expertise"]
    assert {ev["evidence_type"] for ev in amel_rec["evidence"]} >= {"verified_expertise", "station_topic_coverage"}
    assert all("Mention Only" != (r["target_entity"] or {}).get("canonical_name") for r in expert_recs)

    profile = anonymous.get(f"/api/v1/entities/{person_id}")
    assert profile.status_code == 200
    profile_data = profile.get_json()["data"]
    assert len(profile_data["expertise"]) == 2
    assert profile_data["expertise_rule"]
    assert any(rec["id"] == amel_rec["id"] for rec in profile_data["recommendations"])
    assert profile_data["relationships"] == []
    assert "co_mention_method" in profile_data

    # Default expertise without any evidence is rejected.
    assert client.post(f"/api/v1/entities/{person_id}/expertise", json={"topic_slug": "sports"}).status_code == 422


def test_phase6_collaborations_are_separate_and_evidence_backed(app, client):
    login(client)
    station = station_id(client)
    other_station = client.get("/api/v1/stations/radio-jeunes").get_json()["data"]["id"]
    source_id = client.get("/api/v1/sources").get_json()["data"][0]["id"]
    haica = _entity_by_name(client, "HAICA")["id"]

    base = {
        "station_id": station,
        "partner_entity_id": haica,
        "title": "Verified training partnership",
        "description": "Recorded for verification.",
        "source_id": source_id,
        "verification_status": "verified",
    }
    assert client.post("/api/v1/collaborations", json=base).status_code == 403

    login(client, "researcher@example.test", "research-pass-123")
    assert client.post("/api/v1/collaborations", json=base).status_code == 403

    login(client, "admin@example.test", "admin-pass-123")
    wrong_partner = client.post(
        "/api/v1/collaborations",
        json={"station_id": station, "partner_station_id": other_station, "title": "Wrong shape", "collaboration_type": "station_org"},
    )
    assert wrong_partner.status_code == 422
    verified_without_evidence = client.post(
        "/api/v1/collaborations",
        json={"station_id": station, "partner_entity_id": haica, "title": "No evidence", "verification_status": "verified"},
    )
    assert verified_without_evidence.status_code == 422
    wrong_entity_type = client.post(
        "/api/v1/collaborations",
        json={"station_id": station, "partner_entity_id": haica, "title": "Wrong entity", "collaboration_type": "expert_station"},
    )
    assert wrong_entity_type.status_code == 422
    assert client.post(
        "/api/v1/collaborations",
        json={"station_id": station, "partner_entity_id": haica, "title": "   "},
    ).status_code == 422
    assert client.post(
        "/api/v1/collaborations",
        json={"station_id": station, "partner_station_id": station, "title": "Self partner", "collaboration_type": "station_station"},
    ).status_code == 422
    assert client.post(
        "/api/v1/collaborations",
        json={"station_id": station, "partner_station_id": other_station, "title": "Bad dates", "collaboration_type": "station_station", "started_at": "2026-05-02", "ended_at": "2026-05-01"},
    ).status_code == 422

    created = client.post("/api/v1/collaborations", json=base)
    assert created.status_code == 201, created.get_json()
    collab = created.get_json()["data"]
    assert collab["status"] == "proposed"
    assert collab["verification_status"] == "verified"
    assert collab["partner_entity"]["id"] == haica
    assert collab["partner_station"] is None
    assert collab["source_id"] == source_id
    assert collab["created_by"]

    station_pair = client.post(
        "/api/v1/collaborations",
        json={
            "station_id": station,
            "partner_station_id": other_station,
            "collaboration_type": "station_station",
            "title": "Shared reporting week",
            "status": "active",
            "started_at": "2026-05-01",
            "evidence_url": "https://example.test/shared-week",
            "verification_status": "source_reported",
        },
    )
    assert station_pair.status_code == 201, station_pair.get_json()
    pair = station_pair.get_json()["data"]
    assert pair["partner_station"]["id"] == other_station and pair["partner_entity"] is None

    unverified = client.post(
        "/api/v1/collaborations",
        json={"station_id": station, "partner_entity_id": haica, "title": "Unverified note"},
    )
    assert unverified.status_code == 201
    unverified_id = unverified.get_json()["data"]["id"]
    # Marking verified without any evidence is rejected on update too.
    assert client.patch(f"/api/v1/collaborations/{unverified_id}", json={"verification_status": "verified"}).status_code == 422
    assert client.patch(f"/api/v1/collaborations/{unverified_id}", json={"started_at": "2026-05-02", "ended_at": "2026-05-01"}).status_code == 422

    updated = client.patch(
        f"/api/v1/collaborations/{collab['id']}",
        json={"status": "active", "title": "Verified training partnership (phase 2)"},
    )
    assert updated.status_code == 200, updated.get_json()
    assert updated.get_json()["data"]["status"] == "active"
    assert updated.get_json()["data"]["title"] == "Verified training partnership (phase 2)"
    assert client.patch(f"/api/v1/collaborations/{collab['id']}", json={"status": "bogus"}).status_code == 422

    anonymous = app.test_client()
    listing = anonymous.get("/api/v1/collaborations")
    assert listing.status_code == 200
    rows = listing.get_json()["data"]
    assert len(rows) == 3
    assert {row["title"] for row in rows} >= {"Verified training partnership (phase 2)", "Shared reporting week"}
    assert "audience" not in str(rows).lower()
    assert len(anonymous.get("/api/v1/collaborations?status=active").get_json()["data"]) == 2
    detail = anonymous.get(f"/api/v1/collaborations/{pair['id']}")
    assert detail.status_code == 200 and detail.get_json()["data"]["id"] == pair["id"]
    assert anonymous.get("/api/v1/collaborations/does-not-exist").status_code == 404

    with app.app_context():
        assert db.session.query(Collaboration).count() == 3
        assert db.session.query(CollaborationRecommendation).count() == 0
        assert db.session.query(EntityRelationship).count() == 0


def test_phase6_entity_relationships_graph_and_visibility(app, client):
    station, broadcast_id, transcript_id, segment_id = _run_public_broadcast(app, client)
    person_id = _make_entity(app, "Relationship Person", "person")
    haica = _entity_by_name(client, "HAICA")["id"]
    sources = client.get("/api/v1/sources").get_json()["data"]
    source_id = sources[0]["id"]

    login(client, "researcher@example.test", "research-pass-123")
    relationship_payload = {
        "target_entity_id": haica,
        "relationship_type": "guest_on",
        "description": "Interview participant in a public broadcast.",
        "evidence_broadcast_id": broadcast_id,
        "evidence_segment_id": segment_id,
        "verification_status": "source_reported",
    }
    missing_evidence = {
        "target_entity_id": haica,
        "relationship_type": "guest_on",
        "description": "No evidence attached.",
    }
    assert client.post(f"/api/v1/entities/{person_id}/relationships", json=missing_evidence).status_code == 422
    assert client.post(
        f"/api/v1/entities/{person_id}/relationships",
        json={**relationship_payload, "target_entity_id": person_id},
    ).status_code == 422
    created = client.post(f"/api/v1/entities/{person_id}/relationships", json=relationship_payload)
    assert created.status_code == 201, created.get_json()
    rel = created.get_json()["data"]
    assert rel["relationship_type"] == "guest_on"
    assert rel["method"] == "manual-v1"
    assert rel["evidence_broadcast_id"] == broadcast_id
    assert rel["evidence_segment_id"] == segment_id
    assert rel["source_entity"]["id"] == person_id and rel["target_entity"]["id"] == haica
    assert client.post(f"/api/v1/entities/{person_id}/relationships", json=relationship_payload).status_code == 409

    # Regular users cannot curate relationships.
    login(client)
    assert client.post(
        f"/api/v1/entities/{person_id}/relationships",
        json={**relationship_payload, "target_entity_id": haica, "relationship_type": "other_link"},
    ).status_code == 403

    # A private broadcast with private evidence must be hidden from anonymous graph/profile reads.
    login(client, "other@example.test", "other-pass-123")
    private_station = station_id(client)
    private_audio = upload_audio(client, private_station)
    private_response = submit_job(
        client, private_audio, private_station, idem="p6-private", visibility="private", options={"fake_text": FAKE_TEXT}
    )
    assert private_response.status_code == 202, private_response.get_json()
    private_broadcast_id = private_response.get_json()["data"]["job"]["broadcast_id"]
    with app.app_context():
        result = run_worker_once("phase6-private-worker")
        assert result["status"] == "completed"
    login(client, "researcher@example.test", "research-pass-123")
    private_rel = client.post(
        f"/api/v1/entities/{person_id}/relationships",
        json={
            "target_entity_id": haica,
            "relationship_type": "private_interview",
            "evidence_broadcast_id": private_broadcast_id,
            "verification_status": "unverified",
        },
    )
    assert private_rel.status_code == 201, private_rel.get_json()
    private_rel_id = private_rel.get_json()["data"]["id"]

    # Generate recommendations and record a collaboration to appear as separate graph edge types.
    assert client.post("/api/v1/recommendations/generate").status_code == 200
    login(client, "admin@example.test", "admin-pass-123")
    collab_response = client.post(
        "/api/v1/collaborations",
        json={
            "station_id": station,
            "partner_entity_id": haica,
            "title": "Graph collaboration",
            "collaboration_type": "station_org",
            "source_id": source_id,
            "verification_status": "verified",
        },
    )
    assert collab_response.status_code == 201
    collab_id = collab_response.get_json()["data"]["id"]

    anonymous = app.test_client()
    profile = anonymous.get(f"/api/v1/entities/{haica}").get_json()["data"]
    assert profile["co_mention_method"] == "co-mention-v1"
    co_names = {row["canonical_name"] for row in profile["co_mentioned_entities"]}
    assert "Radio Tunisienne" in co_names
    assert profile["topics"]
    assert any(topic["slug"] == "economy-finance" for topic in profile["topics"])
    public_rel_ids = {row["id"] for row in profile["relationships"]}
    assert rel["id"] in public_rel_ids and private_rel_id not in public_rel_ids
    assert any(row["id"] == collab_id for row in profile["collaborations"])
    assert profile["expertise_rule"]
    assert "audience" not in str(profile).lower()

    rel_listing = anonymous.get(f"/api/v1/entities/{haica}/relationships")
    assert rel_listing.status_code == 200
    assert {row["id"] for row in rel_listing.get_json()["data"]} == {rel["id"]}

    # Authenticated researcher sees the private evidence relationship; anonymous does not.
    login(client, "researcher@example.test", "research-pass-123")
    auth_rels = client.get(f"/api/v1/entities/{haica}/relationships").get_json()["data"]
    assert {row["id"] for row in auth_rels} == {rel["id"], private_rel_id}

    graph = anonymous.get("/api/v1/graph")
    assert graph.status_code == 200
    graph_data = graph.get_json()["data"]
    assert graph_data["method"] == "graph-v1"
    assert "No audience statistics are included." in graph_data["note"]
    node_types = {node["type"] for node in graph_data["nodes"]}
    assert {"station", "topic", "entity"} <= node_types
    edge_types = {edge["type"] for edge in graph_data["edges"]}
    assert {"topic_coverage", "entity_mention", "entity_relationship", "recommendation", "collaboration"} <= edge_types
    relationship_edges = [e for e in graph_data["edges"] if e["type"] == "entity_relationship"]
    assert [e["id"] for e in relationship_edges] == [rel["id"]]
    assert relationship_edges[0]["method"] == "manual-v1"
    assert relationship_edges[0]["verification_status"] == "source_reported"
    recommendation_edges = [e for e in graph_data["edges"] if e["type"] == "recommendation"]
    assert recommendation_edges and all("method" in e and "status" in e for e in recommendation_edges)
    collaboration_edges = [e for e in graph_data["edges"] if e["type"] == "collaboration"]
    assert any(e["id"] == collab_id for e in collaboration_edges)
    assert "audience" not in str({k: v for k, v in graph_data.items() if k != "note"}).lower()

    # Researcher graph includes the private relationship; anonymous graph never does.
    researcher_graph = client.get("/api/v1/graph").get_json()["data"]
    assert private_rel_id in {e["id"] for e in researcher_graph["edges"] if e["type"] == "entity_relationship"}
    assert private_rel_id not in {e.get("id") for e in relationship_edges}
