from __future__ import annotations

from flask import Blueprint, current_app, g, redirect, request, send_file

from ..errors import NotFoundError, ValidationError
from ..schemas import UploadTicketIn, parse_body
from ..security import auth_required, verify_download_token, verify_upload_token
from ..services import audio as audio_service
from ..storage import LocalStorage, get_storage
from . import ok


bp = Blueprint("audio", __name__, url_prefix="/api/v1")


@bp.post("/audio/uploads")
@auth_required()
def create_upload():
    payload = parse_body(UploadTicketIn, request.get_json(silent=True) or {})
    audio, upload_url, upload_info = audio_service.create_upload_ticket(g.user, payload)
    return ok(
        {
            "audio": audio_service.serialize_audio(audio),
            "upload": {
                "url": upload_url,
                "method": upload_info["method"],
                "headers": upload_info["headers"],
                "expires_in": int(current_app.config["UPLOAD_TOKEN_MAX_AGE"]),
            },
        },
        status=201,
    )


@bp.put("/audio/<audio_id>/content")
def upload_content(audio_id: str):
    token = request.args.get("token") or request.headers.get("X-Upload-Token")
    if not token:
        raise ValidationError("Upload token is required.")
    if verify_upload_token(token) != audio_id:
        raise ValidationError("Upload token does not match audio.")
    storage = get_storage()
    if not isinstance(storage, LocalStorage):
        raise NotFoundError("Local upload endpoint is not available for this storage backend.")
    data = request.get_data(cache=False)
    audio = audio_service.upload_to_local(audio_id, token, data, request.mimetype)
    return ok({"audio": audio_service.serialize_audio(audio, detail=True)})


@bp.post("/audio/<audio_id>/complete")
@auth_required()
def complete_upload(audio_id: str):
    audio = audio_service.complete_upload(g.user, audio_id)
    return ok({"audio": audio_service.serialize_audio(audio, detail=True)})


@bp.get("/audio/<audio_id>")
@auth_required()
def get_audio(audio_id: str):
    audio = audio_service.get_audio(audio_id)
    audio_service.ensure_audio_access(audio, g.user)
    return ok(audio_service.serialize_audio(audio, detail=True))


@bp.get("/audio/<audio_id>/download-url")
@auth_required()
def download_url(audio_id: str):
    audio = audio_service.get_audio(audio_id)
    return ok(audio_service.create_download_url(audio, g.user))


@bp.get("/audio/<audio_id>/content")
def download_content(audio_id: str):
    token = request.args.get("token")
    if not token:
        raise ValidationError("Download token is required.")
    data = verify_download_token(token)
    if data.get("audio_id") != audio_id:
        raise ValidationError("Download token does not match audio.")
    audio, _ = audio_service.get_audio_for_download(token)
    storage = get_storage()
    if isinstance(storage, LocalStorage):
        path = storage._path(audio.storage_key)
        if not path.is_file():
            raise NotFoundError("Audio object not found.")
        return send_file(path, mimetype=audio.mime_type, as_attachment=False, download_name=audio.original_filename)
    signed = storage.presigned_get(audio.storage_key, int(current_app.config["DOWNLOAD_TOKEN_MAX_AGE"]))
    if signed:
        return redirect(signed)
    raise NotFoundError("Audio object not found.")
