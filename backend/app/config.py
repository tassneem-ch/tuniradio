from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv


BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
APP_DIR = Path(__file__).resolve().parent

# Load the repo-root env files before Config reads os.getenv(). Existing
# environment variables always win, then .env.local, then .env, so production
# (where Render injects env vars and no env file is copied into the image)
# is unaffected. Missing files are ignored by load_dotenv.
for _env_file in (ROOT_DIR / ".env.local", ROOT_DIR / ".env"):
    load_dotenv(_env_file, override=False)

# Neon and other managed providers emit plain "postgresql://" URLs, which make
# SQLAlchemy import psycopg2. This project ships psycopg 3 only, so pin the
# driver explicitly instead of relying on the default.
for _url_var in ("DATABASE_URL", "DATABASE_URL_UNPOOLED"):
    _url = os.environ.get(_url_var, "")
    if _url.startswith("postgres://"):
        os.environ[_url_var] = "postgresql+psycopg://" + _url[len("postgres://"):]
    elif _url.startswith("postgresql://"):
        os.environ[_url_var] = "postgresql+psycopg://" + _url[len("postgresql://"):]


def _bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL", f"sqlite:///{(BACKEND_DIR / 'tuniradio.db').as_posix()}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        # Neon's proxy drops libpq's plaintext SSLRequest preamble on some
        # networks, so handshake over TLS directly. Requires libpq >= 17
        # (psycopg[binary] >= 3.3) and PostgreSQL >= 17 on the server.
        "connect_args": {"sslnegotiation": "direct"},
    }

    JSON_SORT_KEYS = False
    PROPAGATE_EXCEPTIONS = False

    # Frontend build (vite outDir = backend/app/static)
    FRONTEND_DIST = Path(os.getenv("FRONTEND_DIST", str(APP_DIR / "static")))
    STATIC_ASSETS_DIR = FRONTEND_DIST / "assets"

    # Storage: prefer explicit S3_* names, then Neon's AWS_* names. If Neon
    # object-storage credentials are present locally, use them by default.
    STORAGE_BACKEND = os.getenv("STORAGE_BACKEND") or (
        "s3" if os.getenv("AWS_ENDPOINT_URL_S3") else "local"
    )
    LOCAL_STORAGE_DIR = Path(
        os.getenv("LOCAL_STORAGE_DIR", str(BACKEND_DIR / "var" / "storage"))
    )
    STORAGE_BUCKET = os.getenv("STORAGE_BUCKET", "tuniradio-audio")
    S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL") or os.getenv("AWS_ENDPOINT_URL_S3")
    S3_REGION = os.getenv("S3_REGION") or os.getenv("AWS_REGION") or "us-east-1"
    S3_ACCESS_KEY_ID = os.getenv("S3_ACCESS_KEY_ID") or os.getenv("AWS_ACCESS_KEY_ID")
    S3_SECRET_ACCESS_KEY = os.getenv("S3_SECRET_ACCESS_KEY") or os.getenv("AWS_SECRET_ACCESS_KEY")
    S3_FORCE_PATH_STYLE = _bool("S3_FORCE_PATH_STYLE", True)
    UPLOAD_TOKEN_MAX_AGE = int(os.getenv("UPLOAD_TOKEN_MAX_AGE", "900"))
    DOWNLOAD_TOKEN_MAX_AGE = int(os.getenv("DOWNLOAD_TOKEN_MAX_AGE", "300"))

    # Limits / zero-cost guard
    MAX_AUDIO_BYTES = int(os.getenv("MAX_AUDIO_BYTES", str(100 * 1024 * 1024)))
    MAX_STORAGE_BYTES = int(os.getenv("MAX_STORAGE_BYTES", str(4 * 1024 * 1024 * 1024)))
    MAX_AUDIO_DURATION_SECONDS = int(os.getenv("MAX_AUDIO_DURATION_SECONDS", "1800"))
    DAILY_JOB_LIMIT = int(os.getenv("DAILY_JOB_LIMIT", "5"))
    DAILY_USER_JOB_LIMIT = int(os.getenv("DAILY_USER_JOB_LIMIT", "2"))
    RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "30"))
    ALLOW_REGISTRATION = _bool("ALLOW_REGISTRATION", False)

    # Auth
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", False)
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 12
    API_TOKEN_PREFIX = "tr_"

    # ASR / worker
    ASR_PROVIDER = os.getenv("ASR_PROVIDER", "unavailable")  # unavailable | fake | faster_whisper
    ASR_MODEL = os.getenv(
        "ASR_MODEL", "TheBiggyBang/whisper-small-tunisian-derja-ct2"
    )
    ASR_MODEL_VERSION = os.getenv("ASR_MODEL_VERSION", "ct2-int8")
    ASR_DEVICE = os.getenv("ASR_DEVICE", "cpu")
    ASR_COMPUTE_TYPE = os.getenv("ASR_COMPUTE_TYPE", "int8")
    ASR_CPU_THREADS = int(os.getenv("ASR_CPU_THREADS", "4"))
    ASR_LANGUAGE = os.getenv("ASR_LANGUAGE", "ar")
    WORKER_LEASE_SECONDS = int(os.getenv("WORKER_LEASE_SECONDS", "600"))
    WORKER_MAX_ATTEMPTS = int(os.getenv("WORKER_MAX_ATTEMPTS", "3"))
    MODAL_TRIGGER_URL = os.getenv("MODAL_TRIGGER_URL", "")
    MODAL_TRIGGER_SECRET = os.getenv("MODAL_TRIGGER_SECRET") or os.getenv("TRIGGER_SHARED_SECRET", "")
    MODAL_TRIGGER_TIMEOUT_SECONDS = float(os.getenv("MODAL_TRIGGER_TIMEOUT_SECONDS", "15"))

    # Logging
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
