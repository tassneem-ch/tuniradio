from __future__ import annotations

from conftest import login, make_wav, station_id, submit_job, upload_audio

from app.extensions import db
from app.models import Broadcast, ProcessingJob, Station, Transcript, TranscriptSegment
from app.services.worker import run_worker_once


def test_health_and_ready(client):
    assert client.get("/healthz").status_code == 200
    assert client.get("/readyz").get_json()["data"]["status"] == "ready"


def test_login_me_logout_and_csrf(client):
    response = client.post("/api/v1/auth/login", json={"email": "user@example.test", "password": "wrong"})
    assert response.status_code == 401
    login(client)
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.get_json()["data"]["user"]["role"] == "user"
    assert me.get_json()["data"]["csrf_token"]
    # Session mutation without the CSRF header is rejected.
    client.environ_base.pop("HTTP_X_CSRF_TOKEN", None)
    blocked = client.post("/api/v1/tokens", json={"name": "no-csrf"})
    assert blocked.status_code == 403
    login(client)
    out = client.post("/api/v1/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/v1/auth/me").get_json()["data"]["user"] is None


def test_station_registry_seed_search_and_rbac(client):
    listing = client.get("/api/v1/stations")
    assert listing.status_code == 200
    data = listing.get_json()["data"]
    assert len(data) >= 20
    assert any(s["slug"] == "radio-nationale" for s in data)
    search = client.get("/api/v1/stations?q=sfax&type=public").get_json()["data"]
    assert len(search) == 1 and search[0]["slug"] == "radio-sfax"
    detail = client.get("/api/v1/stations/radio-nationale").get_json()["data"]
    assert detail["claims"]
    assert all("source_url" in c and "verification_status" in c for c in detail["claims"])

    login(client)  # regular user
    denied = client.post(
        "/api/v1/stations",
        json={"name": "Denied FM", "station_type": "online"},
    )
    assert denied.status_code == 403

    login(client, "researcher@example.test", "research-pass-123")
    created = client.post(
        "/api/v1/stations",
        json={"name": "Test Community Radio", "station_type": "community", "languages": ["ar"], "region_codes": ["TN-11"]},
    )
    assert created.status_code == 201
    slug = created.get_json()["data"]["slug"]
    claim = client.post(
        f"/api/v1/stations/{slug}/claims",
        json={"field_name": "website_url", "value": "https://example.test", "source_id": client.get("/api/v1/sources").get_json()["data"][0]["id"], "origin": "verified", "verification_status": "verified"},
    )
    assert claim.status_code == 201
    assert claim.get_json()["data"]["website_url"] == "https://example.test"


def test_api_token_auth(client):
    login(client)
    created = client.post("/api/v1/tokens", json={"name": "test-token", "scopes": ["read", "write"]})
    assert created.status_code == 201
    raw = created.get_json()["data"]["token"]
    api = client.application.test_client()
    response = api.get("/api/v1/jobs", headers={"Authorization": f"Bearer {raw}"})
    assert response.status_code == 200
    assert response.get_json()["data"] == []
    bad = api.get("/api/v1/jobs", headers={"Authorization": "Bearer invalid"})
    assert bad.status_code == 401


def test_upload_job_worker_and_transcript_end_to_end(app, client):
    login(client)  # regular user
    station = station_id(client)
    wav = make_wav(0.5)
    audio_id = upload_audio(client, station, data=wav)
    assert upload_audio and audio_id

    response = submit_job(client, audio_id, station, idem="test-job-1", visibility="public")
    assert response.status_code == 202, response.get_json()
    job_id = response.get_json()["data"]["job"]["id"]
    assert response.get_json()["data"]["job"]["status"] == "queued"

    with app.app_context():
        result = run_worker_once("test-worker")
        assert result["job_id"] == job_id
        assert result["status"] == "completed"
        job = db.session.get(ProcessingJob, job_id)
        assert job.status == "completed" and job.progress_pct == 100
        transcript = db.session.query(Transcript).filter_by(job_id=job_id).one()
        assert transcript.is_primary
        assert transcript.full_text.startswith("Fake transcript")
        assert db.session.query(TranscriptSegment).filter_by(transcript_id=transcript.id).count() == 1
        broadcast = db.session.get(Broadcast, job.broadcast_id)
        assert broadcast.visibility == "public"

    status = client.get(f"/api/v1/jobs/{job_id}").get_json()["data"]
    assert status["status"] == "completed"
    transcript = client.get(f"/api/v1/broadcasts/{status['broadcast_id']}/transcript").get_json()["data"]
    assert transcript["transcript"]["is_primary"] is True
    assert transcript["segments"][0]["start_ms"] == 0
    # Public broadcast is visible to an unauthenticated client.
    anonymous = app.test_client()
    assert anonymous.get(f"/api/v1/broadcasts/{status['broadcast_id']}").status_code == 200


def test_idempotency_and_daily_quota(app, client):
    login(client)
    station = station_id(client)
    audio_id = upload_audio(client, station)
    first = submit_job(client, audio_id, station, idem="same-key")
    second = submit_job(client, audio_id, station, idem="same-key")
    assert first.status_code == 202 and second.status_code == 200
    assert first.get_json()["data"]["job"]["id"] == second.get_json()["data"]["job"]["id"]
    with app.app_context():
        assert db.session.query(ProcessingJob).count() == 1
    # The second distinct job reaches this user's daily limit (2).
    second_distinct = submit_job(client, audio_id, station, idem="other-key")
    assert second_distinct.status_code == 202
    third = submit_job(client, audio_id, station, idem="over-limit")
    assert third.status_code == 429
    assert third.get_json()["error"]["code"] == "quota_exceeded"


def test_upload_validation_and_cross_user_access(app, client):
    login(client)
    station = station_id(client)
    bad_mime = client.post(
        "/api/v1/audio/uploads",
        json={"filename": "x.exe", "content_type": "application/x-msdownload", "size_bytes": 10, "station_id": station, "source_type": "upload", "rights_attested": True},
    )
    assert bad_mime.status_code == 422
    no_rights = client.post(
        "/api/v1/audio/uploads",
        json={"filename": "x.wav", "content_type": "audio/wav", "size_bytes": 10, "station_id": station, "source_type": "upload", "rights_attested": False},
    )
    assert no_rights.status_code == 422
    too_big = client.post(
        "/api/v1/audio/uploads",
        json={"filename": "x.wav", "content_type": "audio/wav", "size_bytes": 5_000_000, "station_id": station, "source_type": "upload", "rights_attested": True},
    )
    assert too_big.status_code == 422

    wav = make_wav()
    ticket = client.post(
        "/api/v1/audio/uploads",
        json={"filename": "x.wav", "content_type": "audio/wav", "size_bytes": len(wav), "station_id": station, "source_type": "upload", "rights_attested": True},
    ).get_json()["data"]
    # Wrong byte count must be rejected and mark the upload rejected.
    bad_put = client.put(ticket["upload"]["url"], data=wav + b"x", content_type="audio/wav")
    assert bad_put.status_code == 422

    audio_id = upload_audio(client, station)
    job = submit_job(client, audio_id, station, visibility="private").get_json()["data"]["job"]
    # Another user cannot read the private job or broadcast.
    login(client, "other@example.test", "other-pass-123")
    assert client.get(f"/api/v1/jobs/{job['id']}").status_code == 404
    assert client.get(f"/api/v1/broadcasts/{job['broadcast_id']}").status_code == 404


def test_cancel_and_retry_lifecycle(app, client):
    login(client)
    station = station_id(client)
    audio_id = upload_audio(client, station)
    job = submit_job(client, audio_id, station).get_json()["data"]["job"]
    response = client.post(f"/api/v1/jobs/{job['id']}/cancel", json={"reason": "test cancel"})
    assert response.status_code == 200
    assert response.get_json()["data"]["status"] == "cancelled"
    # Cancelled jobs do not consume a worker slot.
    with app.app_context():
        assert run_worker_once("test-worker") is None
    assert client.post(f"/api/v1/jobs/{job['id']}/retry").status_code == 409


def test_overview_has_no_fabricated_metrics(app, client):
    login(client)
    data = client.get("/api/v1/analytics/overview").get_json()["data"]
    assert data["totals"]["stations"] >= 20
    assert data["totals"]["processed_broadcasts"] == 0
    assert data["topics"] == [] and data["organizations"] == []


def test_phase5_deterministic_analysis_search_and_topics(app, client):
    login(client)
    station = station_id(client)
    audio_id = upload_audio(client, station)
    fake_text = (
        "La startup et l'économie numérique avancent en Tunisie. "
        "La HAICA et Radio Tunisienne discutent du projet startup et de l'économie numérique."
    )
    response = submit_job(client, audio_id, station, idem="analysis-job", visibility="public", options={"fake_text": fake_text})
    assert response.status_code == 202
    job = response.get_json()["data"]["job"]
    with app.app_context():
        result = run_worker_once("analysis-worker")
        assert result["status"] == "completed"

    detail = client.get(f"/api/v1/broadcasts/{job['broadcast_id']}").get_json()["data"]
    analysis = detail["analysis"]
    slugs = {t["slug"] for t in analysis["topics"]}
    assert "economy-finance" in slugs
    assert "business-entrepreneurship" in slugs
    assert "technology-innovation" in slugs
    assert all(t["verification_status"] == "auto_extracted" for t in analysis["topics"])
    assert analysis["keywords"]
    summary_types = {s["type"] for s in analysis["summaries"]}
    assert {"short", "detailed", "key_points"} <= summary_types
    assert all(s["is_ai_generated"] is False for s in analysis["summaries"])
    entity_names = {e["canonical_name"] for e in analysis["entities"]}
    assert {"HAICA", "Radio Tunisienne"} <= entity_names
    assert analysis["languages"]

    topics = client.get("/api/v1/topics").get_json()["data"]
    economy = next(t for t in topics if t["slug"] == "economy-finance")
    assert economy["broadcast_count"] == 1
    entity_list = client.get("/api/v1/entities?q=HAICA").get_json()["data"]
    assert len(entity_list) == 1 and entity_list[0]["mention_count"] == 1
    by_topic = client.get("/api/v1/broadcasts?topic=economy-finance").get_json()["data"]
    assert [b["id"] for b in by_topic] == [job["broadcast_id"]]
    by_entity = client.get(f"/api/v1/broadcasts?entity_id={entity_list[0]['id']}").get_json()["data"]
    assert [b["id"] for b in by_entity] == [job["broadcast_id"]]
    assert all(t["evidence_segment_ids"] for t in analysis["topics"] if t["slug"] != "other")
    assert all(e["segments"] for e in analysis["entities"])

    # Re-analysis replaces previous deterministic rows instead of duplicating them.
    rerun = client.post(f"/api/v1/broadcasts/{job['broadcast_id']}/reanalyze")
    assert rerun.status_code == 200, rerun.get_json()
    rerun_data = rerun.get_json()["data"]
    assert len(rerun_data["topics"]) == len(analysis["topics"])
    assert len(rerun_data["keywords"]) == len(analysis["keywords"])
    assert len(rerun_data["entities"]) == len(analysis["entities"])
    entity_list_after = client.get("/api/v1/entities?q=HAICA").get_json()["data"]
    assert entity_list_after[0]["mention_count"] == 1

    overview = client.get("/api/v1/analytics/overview").get_json()["data"]
    assert overview["totals"]["processed_broadcasts"] == 1
    assert any(t["slug"] == "economy-finance" for t in overview["topics"])
    assert any(o["name"] == "HAICA" for o in overview["organizations"])
