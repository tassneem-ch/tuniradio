from __future__ import annotations

from flask import g, jsonify, request

from ..schemas import parse_body


def serialize_user(user) -> dict:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def ok(data, status: int = 200, meta: dict | None = None, headers: dict | None = None):
    body_meta = {"request_id": getattr(g, "request_id", None)}
    if meta:
        body_meta.update(meta)
    response = jsonify({"data": data, "meta": body_meta})
    response.status_code = status
    for key, value in (headers or {}).items():
        response.headers[key] = value
    return response


def page_meta(total: int, limit: int, offset: int) -> dict:
    return {"total": total, "limit": limit, "offset": offset, "has_more": offset + limit < total}


def parse(model):
    return parse_body(model, request.get_json(silent=True) if request.is_json else {})
