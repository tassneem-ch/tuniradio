from __future__ import annotations

import re
from datetime import date, time
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .errors import ValidationError


MIME_FORMATS = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/x-wav": "wav",
    "audio/wave": "wav",
    "audio/mp4": "m4a",
    "audio/m4a": "m4a",
    "audio/x-m4a": "m4a",
    "audio/ogg": "ogg",
    "application/ogg": "ogg",
    "audio/webm": "webm",
    "video/webm": "webm",
}

STATION_TYPES = {"public", "private", "associative", "community", "online", "other"}
ORIGINS = {"verified", "source_reported", "inferred", "unavailable"}
VERIFICATION_STATUSES = {"unverified", "verified", "disputed", "rejected"}
JOB_STATUSES = {"pending", "queued", "processing", "transcribing", "analyzing", "completed", "failed", "cancelled"}
VISIBILITIES = {"private", "internal", "public"}
SOURCE_TYPES = {"upload", "browser_recording"}


def parse_body(model: type[BaseModel], data: Any) -> Any:
    try:
        return model.model_validate(data)
    except Exception as exc:  # pydantic.ValidationError
        if hasattr(exc, "errors"):
            details = [
                {"field": ".".join(str(p) for p in err.get("loc", [])), "message": err.get("msg", "")}
                for err in exc.errors()
            ]
            raise ValidationError("Request validation failed.", details=details) from exc
        raise ValidationError("Request validation failed.") from exc


def _clean_url(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if not re.match(r"^https?://", value):
        raise ValueError("must start with http:// or https://")
    return value[:500]


class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=200)


class StationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=160)
    name_ar: str | None = Field(default=None, max_length=200)
    name_fr: str | None = Field(default=None, max_length=200)
    station_type: Literal["public", "private", "associative", "community", "online", "other"] = "other"
    country_code: str = Field(default="TN", min_length=2, max_length=2)
    website_url: str | None = None
    description: str | None = Field(default=None, max_length=4000)
    headquarters: str | None = Field(default=None, max_length=200)
    status: Literal["active", "inactive", "unknown"] = "unknown"
    aliases: list[str] = Field(default_factory=list, max_length=30)
    region_codes: list[str] = Field(default_factory=list, max_length=30)
    languages: list[str] = Field(default_factory=list, max_length=20)
    source_id: str | None = None

    @field_validator("country_code")
    @classmethod
    def country_upper(cls, v: str) -> str:
        v = v.upper()
        if not re.fullmatch(r"[A-Z]{2}", v):
            raise ValueError("must be a two-letter country code")
        return v

    @field_validator("website_url")
    @classmethod
    def url_ok(cls, v):
        return _clean_url(v)


class StationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    name_ar: str | None = Field(default=None, max_length=200)
    name_fr: str | None = Field(default=None, max_length=200)
    station_type: Literal["public", "private", "associative", "community", "online", "other"] | None = None
    website_url: str | None = None
    description: str | None = Field(default=None, max_length=4000)
    headquarters: str | None = Field(default=None, max_length=200)
    status: Literal["active", "inactive", "unknown"] | None = None

    @field_validator("website_url")
    @classmethod
    def url_ok(cls, v):
        return _clean_url(v)


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    source_type: Literal["regulator", "broadcaster", "station_site", "directory", "research", "press", "manual"]
    url: str
    country_codes: list[str] = Field(default_factory=lambda: ["TN"])
    categories: list[str] = Field(default_factory=list)
    access_method: str = Field(default="public_web", max_length=80)
    license_terms: str | None = Field(default=None, max_length=2000)
    reliability_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("url")
    @classmethod
    def url_ok(cls, v):
        out = _clean_url(v)
        if not out:
            raise ValueError("url is required")
        return out


class ClaimCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    field_name: str = Field(min_length=1, max_length=60)
    value: Any
    source_id: str
    source_url: str | None = None
    origin: Literal["verified", "source_reported", "inferred", "unavailable"] = "source_reported"
    verification_status: Literal["unverified", "verified", "disputed", "rejected"] = "unverified"
    confidence: float | None = Field(default=None, ge=0, le=1)
    checked_at: str | None = None

    @field_validator("source_url")
    @classmethod
    def url_ok(cls, v):
        return _clean_url(v)


class UploadTicketIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=255)
    content_type: str = Field(min_length=3, max_length=100)
    size_bytes: int = Field(gt=0)
    station_id: str
    source_type: Literal["upload", "browser_recording"] = "upload"
    rights_attested: bool
    rights_notes: str | None = Field(default=None, max_length=1000)

    @field_validator("content_type")
    @classmethod
    def known_mime(cls, v: str) -> str:
        v = v.lower().split(";")[0].strip()
        if v not in MIME_FORMATS:
            raise ValueError("unsupported audio content type")
        return v

    @model_validator(mode="after")
    def rights(self):
        if not self.rights_attested:
            raise ValueError("rights_attested must be true")
        return self


class JobCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio_id: str
    station_id: str
    title: str | None = Field(default=None, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    broadcast_date: date | None = None
    broadcast_time: time | None = None
    source_note: str | None = Field(default=None, max_length=500)
    visibility: Literal["private", "internal", "public"] = "private"
    options: dict = Field(default_factory=dict)


class TokenCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    scopes: list[str] = Field(default_factory=lambda: ["read", "write"])
    expires_days: int | None = Field(default=None, ge=1, le=365)


class CancelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=300)


class RecommendationReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["suggested", "reviewed", "accepted", "dismissed"]
    review_note: str | None = Field(default=None, max_length=1000)


class CollaborationCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    collaboration_type: Literal[
        "station_org", "station_station", "expert_station", "brand_station", "programme", "other"
    ] = "programme"
    station_id: str
    partner_station_id: str | None = None
    partner_entity_id: str | None = None
    title: str = Field(min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    status: Literal["proposed", "active", "completed", "cancelled"] = "proposed"
    started_at: date | None = None
    ended_at: date | None = None
    source_id: str | None = None
    evidence_url: str | None = None
    verification_status: Literal[
        "unverified", "source_reported", "verified", "disputed", "rejected"
    ] = "unverified"

    @field_validator("evidence_url")
    @classmethod
    def evidence_url_ok(cls, v):
        return _clean_url(v)


class CollaborationUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    status: Literal["proposed", "active", "completed", "cancelled"] | None = None
    started_at: date | None = None
    ended_at: date | None = None
    source_id: str | None = None
    evidence_url: str | None = None
    verification_status: Literal[
        "unverified", "source_reported", "verified", "disputed", "rejected"
    ] | None = None

    @field_validator("evidence_url")
    @classmethod
    def evidence_url_ok(cls, v):
        return _clean_url(v)


class ParticipantCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    person_id: str
    role: Literal["host", "presenter", "guest", "interviewee", "expert", "other"]
    evidence_segment_id: str | None = None
    source_id: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class ExpertiseCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic_slug: str | None = Field(default=None, max_length=120)
    keyword: str | None = Field(default=None, max_length=160)
    source_id: str | None = None
    broadcast_id: str | None = None
    evidence_segment_id: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class RelationshipCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target_entity_id: str
    relationship_type: str = Field(pattern=r"^[a-z][a-z0-9_]{1,59}$")
    description: str | None = Field(default=None, max_length=1000)
    evidence_broadcast_id: str | None = None
    evidence_segment_id: str | None = None
    source_id: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    verification_status: Literal[
        "unverified", "source_reported", "verified", "disputed", "rejected"
    ] = "unverified"
