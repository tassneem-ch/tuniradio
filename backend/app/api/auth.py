from __future__ import annotations

from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, g, jsonify, request
from flask_login import login_user, logout_user
from sqlalchemy import func, select

from ..errors import AuthError, ConflictError, ValidationError
from ..extensions import db
from ..models import User, utcnow
from ..schemas import LoginIn, TokenCreateIn, parse_body
from ..security import (
    auth_required,
    current_user_or_none,
    make_csrf_token,
    set_csrf_cookie,
    audit,
)
from ..services import auth as auth_service
from . import ok, serialize_user


bp = Blueprint("auth", __name__, url_prefix="/api/v1")


@bp.post("/auth/login")
def login():
    payload = parse_body(LoginIn, request.get_json(silent=True) or {})
    user = auth_service.authenticate(payload.email, payload.password)
    login_user(user, remember=False)
    csrf = make_csrf_token()
    response = ok({"user": serialize_user(user), "csrf_token": csrf})
    set_csrf_cookie(response, csrf)
    audit("auth.login", "user", user.id)
    db.session.commit()
    return response


@bp.post("/auth/register")
def register():
    if not current_app.config.get("ALLOW_REGISTRATION", False):
        raise AuthError("Registration is disabled. Ask an administrator for an account.", status_code=403, code="registration_disabled")
    body = request.get_json(silent=True) or {}
    email = str(body.get("email") or "")
    password = str(body.get("password") or "")
    display_name = str(body.get("display_name") or "")
    user = auth_service.create_user(email, password, display_name, "user")
    login_user(user, remember=False)
    csrf = make_csrf_token()
    response = ok({"user": serialize_user(user), "csrf_token": csrf}, status=201)
    set_csrf_cookie(response, csrf)
    return response


@bp.post("/auth/logout")
@auth_required()
def logout():
    user = current_user_or_none()
    logout_user()
    response = ok({"logged_out": True})
    response.delete_cookie("csrf_token")
    if user:
        audit("auth.logout", "user", user.id)
        db.session.commit()
    return response


@bp.get("/auth/me")
def me():
    user = current_user_or_none()
    if user is None:
        return ok({"user": None, "csrf_token": None})
    payload = {"user": serialize_user(user), "csrf_token": None}
    response = ok(payload)
    if getattr(g, "auth_type", None) == "session":
        csrf = request.cookies.get("csrf_token") or make_csrf_token()
        payload["csrf_token"] = csrf
        response = ok(payload)
        set_csrf_cookie(response, csrf)
    return response


@bp.get("/tokens")
@auth_required()
def list_tokens():
    user = g.user
    tokens = auth_service.list_api_tokens(user)
    return ok(
        [
            {
                "id": t.id,
                "name": t.name,
                "token_prefix": t.token_prefix,
                "scopes": t.scopes,
                "expires_at": t.expires_at.isoformat() if t.expires_at else None,
                "revoked_at": t.revoked_at.isoformat() if t.revoked_at else None,
                "last_used_at": t.last_used_at.isoformat() if t.last_used_at else None,
                "created_at": t.created_at.isoformat() if t.created_at else None,
            }
            for t in tokens
        ]
    )


@bp.post("/tokens")
@auth_required()
def create_token():
    payload = parse_body(TokenCreateIn, request.get_json(silent=True) or {})
    raw, token = auth_service.create_api_token(g.user, payload.name, payload.scopes, payload.expires_days)
    audit("token.create", "api_token", token.id)
    db.session.commit()
    return ok(
        {
            "id": token.id,
            "name": token.name,
            "token_prefix": token.token_prefix,
            "token": raw,
            "scopes": token.scopes,
            "expires_at": token.expires_at.isoformat() if token.expires_at else None,
        },
        status=201,
    )


@bp.delete("/tokens/<token_id>")
@auth_required()
def revoke_token(token_id: str):
    token = auth_service.revoke_api_token(g.user, token_id)
    audit("token.revoke", "api_token", token.id)
    db.session.commit()
    return ok({"id": token.id, "revoked_at": token.revoked_at.isoformat() if token.revoked_at else None})
