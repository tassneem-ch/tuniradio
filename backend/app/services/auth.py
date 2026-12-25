from __future__ import annotations

import re
from datetime import timedelta

from flask import current_app
from sqlalchemy import func, select

from ..errors import AuthError, ConflictError, NotFoundError, ValidationError
from ..extensions import db
from ..models import ApiToken, User, utcnow
from ..security import generate_api_token, hash_token


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def create_user(email: str, password: str, display_name: str = "", role: str = "user") -> User:
    email = normalize_email(email)
    if not EMAIL_RE.fullmatch(email):
        raise ValidationError("A valid email address is required.")
    if len(password or "") < 8:
        raise ValidationError("Password must be at least 8 characters.")
    if role not in {"admin", "researcher", "user"}:
        raise ValidationError("Invalid role.")
    if db.session.scalar(select(User).where(func.lower(User.email) == email)):
        raise ConflictError("A user with this email already exists.")
    user = User(email=email, display_name=(display_name or email.split("@")[0])[:120], role=role)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user


def authenticate(email: str, password: str) -> User:
    email = normalize_email(email)
    user = db.session.scalar(select(User).where(func.lower(User.email) == email))
    if user is None or not user.is_active or not user.check_password(password):
        raise AuthError("Invalid email or password.")
    user.last_login_at = utcnow()
    db.session.commit()
    return user


def create_api_token(user: User, name: str, scopes: list[str] | None = None, expires_days: int | None = None) -> tuple[str, ApiToken]:
    raw, prefix, token_hash = generate_api_token()
    token = ApiToken(
        user_id=user.id,
        name=name.strip()[:120] or "api-token",
        token_prefix=prefix,
        token_hash=token_hash,
        scopes=scopes or ["read", "write"],
        expires_at=utcnow() + timedelta(days=expires_days) if expires_days else None,
    )
    db.session.add(token)
    db.session.commit()
    return raw, token


def list_api_tokens(user: User) -> list[ApiToken]:
    return list(db.session.scalars(select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.created_at.desc())))


def revoke_api_token(user: User, token_id: str) -> ApiToken:
    token = db.session.get(ApiToken, token_id)
    if token is None or token.user_id != user.id:
        raise NotFoundError("API token not found.")
    if token.revoked_at is None:
        token.revoked_at = utcnow()
        db.session.commit()
    return token


def bootstrap_user(email: str, password: str, display_name: str, role: str) -> User:
    return create_user(email, password, display_name, role)
