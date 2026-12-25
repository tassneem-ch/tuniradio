from __future__ import annotations

import io
import sys
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app import create_app  # noqa: E402
from app.extensions import db  # noqa: E402
from app.seed import seed_all  # noqa: E402
from app.services.auth import create_user  # noqa: E402


def make_wav(seconds: float = 0.25, rate: int = 16000) -> bytes:
    frames = int(seconds * rate)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(b"\x00\x00" * frames)
    return buffer.getvalue()


@pytest.fixture()
def app(tmp_path):
    application = create_app(
        overrides={
            "TESTING": True,
            "SECRET_KEY": "test-secret-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(tmp_path / 'test.db').as_posix()}",
            "STORAGE_BACKEND": "local",
            "LOCAL_STORAGE_DIR": tmp_path / "storage",
            "FRONTEND_DIST": tmp_path / "frontend-dist",
            "ASR_PROVIDER": "fake",
            "MAX_AUDIO_BYTES": 2_000_000,
            "MAX_STORAGE_BYTES": 50_000_000,
            "MAX_AUDIO_DURATION_SECONDS": 60,
            "DAILY_JOB_LIMIT": 5,
            "DAILY_USER_JOB_LIMIT": 2,
            "WORKER_MAX_ATTEMPTS": 3,
            "WORKER_LEASE_SECONDS": 600,
        }
    )
    with application.app_context():
        db.create_all()
        seed_all()
        create_user("admin@example.test", "admin-pass-123", "Admin", "admin")
        create_user("researcher@example.test", "research-pass-123", "Researcher", "researcher")
        create_user("user@example.test", "user-pass-123", "User", "user")
        create_user("other@example.test", "other-pass-123", "Other", "user")
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def login(client, email="user@example.test", password="user-pass-123"):
    response = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.get_json()
    csrf = response.get_json()["data"]["csrf_token"]
    client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf
    return response


def station_id(client, slug="radio-nationale"):
    response = client.get(f"/api/v1/stations/{slug}")
    assert response.status_code == 200
    return response.get_json()["data"]["id"]


def upload_audio(client, station, data=None, filename="clip.wav", content_type="audio/wav"):
    data = data if data is not None else make_wav()
    ticket = client.post(
        "/api/v1/audio/uploads",
        json={
            "filename": filename,
            "content_type": content_type,
            "size_bytes": len(data),
            "station_id": station,
            "source_type": "upload",
            "rights_attested": True,
            "rights_notes": "Generated test tone; no third-party rights.",
        },
    )
    assert ticket.status_code == 201, ticket.get_json()
    payload = ticket.get_json()["data"]
    upload = payload["upload"]
    put = client.put(upload["url"], data=data, content_type=content_type, headers=upload.get("headers", {}))
    assert put.status_code == 200, put.get_json()
    complete = client.post(f"/api/v1/audio/{payload['audio']['id']}/complete")
    assert complete.status_code == 200, complete.get_json()
    return payload["audio"]["id"]


def submit_job(client, audio_id, station, *, idem=None, visibility="private", options=None):
    headers = {}
    if idem:
        headers["Idempotency-Key"] = idem
    response = client.post(
        "/api/v1/jobs",
        json={
            "audio_id": audio_id,
            "station_id": station,
            "title": "Test bulletin",
            "description": "Test broadcast generated for automated verification.",
            "visibility": visibility,
            "options": options or {},
        },
        headers=headers,
    )
    return response
