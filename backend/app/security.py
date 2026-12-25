from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlparse

from flask import current_app, g, jsonify, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from .errors import AuthError, ForbiddenError
from .extensions import db
from .models import ApiToken, AuditLog, User, utcnow


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def generate_api_token() -> tuple[str, str, str]:
    prefix = current_app.config.get("API_TOKEN_PREFIX", "tr_")
    prefix_part = secrets.token_hex(4)
    raw = f"{prefix}{prefix_part}_{secrets.token_urlsafe(32)}"
    return raw, f"{prefix}{prefix_part}", hash_token(raw)


def _token_expired(token: ApiToken) -> bool:
    if token.expires_at is None:
        return False
    expires = token.expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires <= utcnow()


def verify_api_token(raw: str) -> tuple[User, ApiToken] | None:
    token = db.session.scalar(db.select(ApiToken).where(ApiToken.token_hash == hash_token(raw)))
    if token is None or token.revoked_at is not None or _token_expired(token):
        return None
    user = db.session.get(User, token.user_id)
    if user is None or not user.is_active:
        return None
    token.last_used_at = utcnow()
    return user, token


def current_user_or_none() -> User | None:
    return getattr(g, "user", None)


def auth_required(*roles: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = current_user_or_none()
            if user is None:
                raise AuthError("Authentication required.")
            if roles and not user.has_role(*roles):
                raise ForbiddenError("You do not have permission to perform this action.")
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def optional_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        return fn(*args, **kwargs)

    return wrapper


def require_role(user: User, *roles: str) -> None:
    if not user.has_role(*roles):
        raise ForbiddenError("You do not have permission to perform this action.")


def make_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_csrf_cookie(response, token: str | None = None):
    token = token or make_csrf_token()
    response.set_cookie(
        "csrf_token",
        token,
        httponly=False,
        secure=current_app.config["SESSION_COOKIE_SECURE"],
        samesite="Lax",
        max_age=60 * 60 * 12,
    )
    return response, token


def check_csrf() -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    if not request.path.startswith("/api/"):
        return
    if getattr(g, "auth_type", None) != "session":
        return
    if request.path == "/api/v1/auth/login":
        return
    if request.endpoint == "audio.upload_content":
        # Presigned-equivalent upload URLs carry their own short-lived signature.
        return
    cookie = request.cookies.get("csrf_token")
    header = request.headers.get("X-CSRF-Token")
    if not cookie or not header or not hmac.compare_digest(cookie, header):
        raise ForbiddenError("CSRF token missing or invalid.")


def upload_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="tuniradio-audio-upload")


def download_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="tuniradio-audio-download")


def make_upload_token(audio_id: str) -> str:
    return upload_serializer().dumps({"audio_id": audio_id})


def verify_upload_token(token: str) -> str:
    try:
        data = upload_serializer().loads(token, max_age=current_app.config["UPLOAD_TOKEN_MAX_AGE"])
    except SignatureExpired as exc:
        raise AuthError("Upload URL has expired.") from exc
    except BadSignature as exc:
        raise AuthError("Invalid upload token.") from exc
    audio_id = data.get("audio_id") if isinstance(data, dict) else None
    if not audio_id:
        raise AuthError("Invalid upload token.")
    return audio_id


def make_download_token(audio_id: str, user_id: str) -> str:
    return download_serializer().dumps({"audio_id": audio_id, "user_id": user_id})


def verify_download_token(token: str) -> dict:
    try:
        data = download_serializer().loads(token, max_age=current_app.config["DOWNLOAD_TOKEN_MAX_AGE"])
    except SignatureExpired as exc:
        raise AuthError("Download URL has expired.") from exc
    except BadSignature as exc:
        raise AuthError("Invalid download token.") from exc
    if not isinstance(data, dict) or not data.get("audio_id"):
        raise AuthError("Invalid download token.")
    return data


def client_ip_hash() -> str | None:
    raw = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
    if not raw:
        return None
    return hashlib.sha256((current_app.config["SECRET_KEY"] + "|" + raw).encode("utf-8")).hexdigest()[:32]


def audit(action: str, resource_type: str, resource_id: str | None = None, meta: dict | None = None) -> None:
    user = current_user_or_none()
    db.session.add(
        AuditLog(
            actor_user_id=getattr(user, "id", None),
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            ip_hash=client_ip_hash(),
            meta=meta or {},
        )
    )


def role_allowed_url(url: str) -> bool:
    """Reserved for future redirect validation; only same-origin relative URLs are accepted."""
    parsed = urlparse(url)
    return parsed.scheme == "" and parsed.netloc == ""
