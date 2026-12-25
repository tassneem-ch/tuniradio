from __future__ import annotations

import hashlib
from datetime import timedelta

from flask import current_app, url_for
from sqlalchemy import func, select

from ..asr import probe_wav
from ..errors import ForbiddenError, NotFoundError, QuotaExceededError, ValidationError
from ..extensions import db
from ..models import AudioFile, ProcessingJob, Station, User, utcnow
from ..schemas import MIME_FORMATS, UploadTicketIn
from ..security import make_download_token, make_upload_token, verify_download_token
from ..storage import StorageError, get_storage


def stored_bytes() -> int:
    return int(
        db.session.scalar(
            select(func.coalesce(func.sum(AudioFile.size_bytes), 0)).where(
                AudioFile.status.notin_(["deleted", "rejected"])
            )
        )
        or 0
    )


def serialize_audio(audio: AudioFile, *, detail: bool = False) -> dict:
    data = {
        "id": audio.id,
        "station_id": audio.station_id,
        "original_filename": audio.original_filename,
        "mime_type": audio.mime_type,
        "format": audio.format,
        "size_bytes": audio.size_bytes,
        "duration_ms": audio.duration_ms,
        "source_type": audio.source_type,
        "status": audio.status,
        "created_at": audio.created_at.isoformat() if audio.created_at else None,
        "uploaded_at": audio.uploaded_at.isoformat() if audio.uploaded_at else None,
        "validated_at": audio.validated_at.isoformat() if audio.validated_at else None,
        "retention_until": audio.retention_until.isoformat() if audio.retention_until else None,
    }
    if detail:
        data["sha256"] = audio.sha256
        data["rights_attested"] = audio.rights_attested
        data["rights_notes"] = audio.rights_notes
        data["sample_rate"] = audio.sample_rate
        data["channels"] = audio.channels
    return data


def get_audio(audio_id: str) -> AudioFile:
    audio = db.session.get(AudioFile, audio_id)
    if audio is None:
        raise NotFoundError("Audio not found.")
    return audio


def ensure_audio_access(audio: AudioFile, user: User) -> None:
    if audio.owner_user_id != user.id and not user.has_role("admin", "researcher"):
        raise ForbiddenError("You do not have access to this audio.")


def create_upload_ticket(user: User, payload: UploadTicketIn) -> tuple[AudioFile, str, dict]:
    station = db.session.get(Station, payload.station_id)
    if station is None:
        raise ValidationError("Unknown station_id.")
    max_bytes = int(current_app.config["MAX_AUDIO_BYTES"])
    if payload.size_bytes > max_bytes:
        raise ValidationError(f"File exceeds the {max_bytes} byte limit.")
    if payload.source_type == "upload" and MIME_FORMATS.get(payload.content_type) == "webm":
        raise ValidationError("WebM is accepted only for browser recordings.")
    if stored_bytes() + payload.size_bytes > int(current_app.config["MAX_STORAGE_BYTES"]):
        raise QuotaExceededError(
            "Storage quota is temporarily exhausted. The upload was not accepted; try again when space is available."
        )

    storage = get_storage()
    audio_id = None
    # Build a stable id first so the object key and URL can be returned together.
    import uuid

    audio_id = str(uuid.uuid4())
    key = storage.create_key(audio_id, payload.filename)
    audio = AudioFile(
        id=audio_id,
        owner_user_id=user.id,
        station_id=station.id,
        storage_backend=storage.name,
        storage_bucket=storage.bucket,
        storage_key=key,
        original_filename=payload.filename[:255],
        mime_type=payload.content_type,
        format=MIME_FORMATS.get(payload.content_type, "unknown"),
        size_bytes=payload.size_bytes,
        source_type=payload.source_type,
        rights_attested=payload.rights_attested,
        rights_notes=payload.rights_notes,
        retention_until=utcnow() + timedelta(days=int(current_app.config["RETENTION_DAYS"])),
        status="awaiting_upload",
    )
    db.session.add(audio)
    db.session.commit()

    token = make_upload_token(audio.id)
    presigned = storage.presigned_put(key, payload.content_type, int(current_app.config["UPLOAD_TOKEN_MAX_AGE"]))
    if presigned:
        upload_url, method, headers = presigned, "PUT", {"Content-Type": payload.content_type}
    else:
        upload_url = url_for("audio.upload_content", audio_id=audio.id)
        method, headers = "PUT", {"Content-Type": payload.content_type, "X-Upload-Token": token}
    return audio, upload_url, {"method": method, "headers": headers}


def _finish_upload(audio: AudioFile, actual_size: int, sha256: str) -> AudioFile:
    if actual_size <= 0:
        audio.status = "rejected"
        db.session.commit()
        raise ValidationError("Empty audio file.")
    if actual_size > int(current_app.config["MAX_AUDIO_BYTES"]):
        audio.status = "rejected"
        db.session.commit()
        raise ValidationError("Audio file exceeds the maximum size.")
    if actual_size != audio.size_bytes:
        audio.status = "rejected"
        db.session.commit()
        raise ValidationError("Uploaded size does not match the declared size.")
    probe = None
    if audio.format == "wav":
        path = None
        try:
            # For local storage we can inspect the just-written file without a download.
            from ..storage import LocalStorage

            storage = get_storage()
            if isinstance(storage, LocalStorage):
                path = storage._path(audio.storage_key)  # same-package private helper
        except Exception:
            path = None
        if path is not None and path.is_file():
            probe = probe_wav(path)
            if probe is None:
                audio.status = "rejected"
                db.session.commit()
                raise ValidationError("The file is not a valid uncompressed WAV recording.")
    if probe is not None:
        max_duration_ms = int(current_app.config["MAX_AUDIO_DURATION_SECONDS"]) * 1000
        if probe.duration_ms is not None and probe.duration_ms > max_duration_ms:
            audio.status = "rejected"
            db.session.commit()
            raise ValidationError("Audio duration exceeds the configured limit.")
        audio.duration_ms = probe.duration_ms
        audio.sample_rate = probe.sample_rate
        audio.channels = probe.channels
    audio.sha256 = sha256
    audio.size_bytes = actual_size
    audio.uploaded_at = utcnow()
    audio.status = "uploaded"
    db.session.commit()
    return audio


def upload_to_local(audio_id: str, token: str, data: bytes, content_type: str | None = None) -> AudioFile:
    from ..security import verify_upload_token

    if verify_upload_token(token) != audio_id:
        raise ValidationError("Upload token does not match audio.")
    audio = get_audio(audio_id)
    if audio.status not in {"awaiting_upload"}:
        raise ValidationError("Audio has already been uploaded or rejected.")
    if len(data) == 0:
        raise ValidationError("Empty audio file.")
    if len(data) > int(current_app.config["MAX_AUDIO_BYTES"]):
        audio.status = "rejected"
        db.session.commit()
        raise ValidationError("Audio file exceeds the maximum size.")
    storage = get_storage()
    storage.put_bytes(audio.storage_key, data, content_type or audio.mime_type)
    return _finish_upload(audio, len(data), hashlib.sha256(data).hexdigest())


def complete_upload(user: User, audio_id: str) -> AudioFile:
    audio = get_audio(audio_id)
    ensure_audio_access(audio, user)
    if audio.status == "uploaded" or audio.status == "validated":
        return audio
    if audio.status not in {"awaiting_upload"}:
        raise ValidationError("Audio cannot be completed in its current state.")
    storage = get_storage()
    try:
        head = storage.head(audio.storage_key)
    except StorageError as exc:
        raise ValidationError("The uploaded object was not found in storage.") from exc
    if int(head["size"]) != audio.size_bytes:
        raise ValidationError("Uploaded object size does not match the declared size.")
    # Local uploads are finalized in _finish_upload; S3 objects are finalized here.
    from ..storage import LocalStorage

    if isinstance(storage, LocalStorage):
        path = storage._path(audio.storage_key)
        data = path.read_bytes()
        return _finish_upload(audio, len(data), hashlib.sha256(data).hexdigest())
    audio.uploaded_at = utcnow()
    audio.status = "uploaded"
    db.session.commit()
    return audio


def get_audio_for_download(token: str) -> tuple[AudioFile, dict]:
    data = verify_download_token(token)
    audio = get_audio(data["audio_id"])
    return audio, data


def create_download_url(audio: AudioFile, user: User) -> dict:
    ensure_audio_access(audio, user)
    storage = get_storage()
    signed = storage.presigned_get(audio.storage_key, int(current_app.config["DOWNLOAD_TOKEN_MAX_AGE"]))
    if signed:
        return {"url": signed, "expires_in": int(current_app.config["DOWNLOAD_TOKEN_MAX_AGE"])}
    token = make_download_token(audio.id, user.id)
    return {
        "url": url_for("audio.download_content", audio_id=audio.id, token=token),
        "expires_in": int(current_app.config["DOWNLOAD_TOKEN_MAX_AGE"]),
    }
