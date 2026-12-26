"""Modal on-demand CPU worker for TuniRadio.

Deploy from the repository root:
    python -m modal deploy backend/modal_worker.py

Invoke one queued job now:
    python -m modal run backend/modal_worker.py::process_one

The scheduled `sweep` function is an hourly recovery path. It uses a tiny image
and only starts the worker container when asked; the worker itself always runs
one job and exits, so the platform scales back to zero.
"""
from __future__ import annotations

import os
import sys

# Make the backend importable before any app module reads Config.
sys.path.insert(0, "/app/backend")
os.environ.setdefault("STORAGE_BACKEND", "s3")
os.environ.setdefault("ASR_PROVIDER", "faster_whisper")
os.environ.setdefault("ASR_DEVICE", "cpu")
os.environ.setdefault("ASR_COMPUTE_TYPE", "int8")
os.environ.setdefault("ASR_CPU_THREADS", "4")

import modal

app = modal.App("tuniradio-worker")
trigger_image = modal.Image.debian_slim(python_version="3.12").pip_install("fastapi[standard]")

model_cache = modal.Volume.from_name("tuniradio-model-cache", create_if_missing=True)

worker_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg")
    .pip_install(
        "Flask==3.1.0",
        "Flask-SQLAlchemy==3.1.1",
        "Flask-Migrate==4.1.0",
        "Flask-Login==0.6.3",
        "Flask-WTF==1.2.2",
        "SQLAlchemy==2.0.36",
        "alembic==1.14.0",
        "pydantic==2.10.4",
        "python-dotenv==1.0.1",
        "argon2-cffi==23.1.0",
        "itsdangerous==2.2.0",
        "psycopg[binary]==3.2.3",
        "boto3==1.35.90",
        "requests==2.32.3",
        "email-validator==2.2.0",
        "faster-whisper==1.2.1",
        "av>=11,<19",
        "huggingface-hub>=0.27",
    )
    .add_local_dir(
        "backend",
        remote_path="/app/backend",
        copy=True,
        ignore=["**/__pycache__/**", "**/*.pyc", "**/.pytest_cache/**"],
    )
    .env(
        {
            "HF_HOME": "/cache/huggingface",
            "PYTHONUNBUFFERED": "1",
        }
    )
    .workdir("/app/backend")
)


@app.function(
    image=worker_image,
    secrets=[modal.Secret.from_name("tuniradio-env")],
    volumes={"/cache": model_cache},
    cpu=4,
    memory=8192,
    timeout=3600,
    max_containers=1,
)
def process_one():
    """Claim and process at most one queued TuniRadio job; return its status."""
    from app import create_app
    from app.services.worker import run_worker_once

    flask_app = create_app()
    with flask_app.app_context():
        result = run_worker_once()
        catalog = os.getenv("ASR_MODEL", "unknown")
        print({"worker": "modal", "asr_model": catalog, "result": result})
        return result


@app.function(
    image=trigger_image,
    secrets=[modal.Secret.from_name("tuniradio-env")],
    timeout=60,
)
@modal.asgi_app()
def trigger():
    """Authenticated webhook used by Flask to start one worker without waiting for the hourly sweep.

    A tiny raw Starlette app is used instead of FastAPI parameter validation so the
    shared-secret header check works consistently across Modal/FastAPI versions.
    """
    import hmac
    import os

    from starlette.applications import Starlette
    from starlette.responses import JSONResponse
    from starlette.routing import Route

    async def handle(request):
        expected = os.getenv("TRIGGER_SHARED_SECRET", "")
        supplied = request.headers.get("x-tuniradio-trigger", "")
        if not expected or not hmac.compare_digest(supplied, expected):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        process_one.spawn()
        return JSONResponse({"accepted": True, "worker": "modal"})

    return Starlette(routes=[Route("/", handle, methods=["POST"])])


@app.function(
    image=modal.Image.debian_slim(python_version="3.12"),
    schedule=modal.Cron("0 * * * *"),
    timeout=300,
)
def sweep():
    """Hourly recovery sweep. Spawns the worker only when there may be queued work."""
    result = process_one.remote()
    print({"sweep": "modal", "result": result})
    return result
