from __future__ import annotations

import os
from pathlib import Path


BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent
APP_DIR = Path(__file__).resolve().parent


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
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    JSON_SORT_KEYS = False
    PROPAGATE_EXCEPTIONS = False

    # Frontend build (vite outDir = backend/app/static)
    FRONTEND_DIST = Path(os.getenv("FRONTEND_DIST", str(APP_DIR / "static")))
    STATIC_ASSETS_DIR = FRONTEND_DIST / "assets"

    # Storage
    STORAGE_BACKEND = os.getenv("STORAGE_BACKEND", "local")  # local | s3
    LOCAL_STORAGE_DIR = Path(
        os.getenv("LOCAL_STORAGE_DIR", str(BACKEND_DIR / "var" / "storage"))
    )
    STORAGE_BUCKET = os.getenv("STORAGE_BUCKET", "tuniradio-audio")
    S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL")
    S3_REGION = os.getenv("S3_REGION", "us-east-1")
    S3_ACCESS_KEY_ID = os.getenv("S3_ACCESS_KEY_ID")
    S3_SECRET_ACCESS_KEY = os.getenv("S3_SECRET_ACCESS_KEY")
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

    # Logging
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
