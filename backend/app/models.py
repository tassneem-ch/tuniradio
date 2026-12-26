from __future__ import annotations

import uuid
from datetime import datetime, timezone

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask_login import UserMixin

from .extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id() -> str:
    return str(uuid.uuid4())


class TimestampMixin:
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


_password_hasher = PasswordHasher()


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    email = db.Column(db.String(320), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    display_name = db.Column(db.String(120), nullable=False, default="")
    role = db.Column(db.String(20), nullable=False, default="user")  # admin|researcher|user
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime(timezone=True))

    api_tokens = db.relationship(
        "ApiToken", back_populates="user", cascade="all, delete-orphan"
    )

    def set_password(self, password: str) -> None:
        self.password_hash = _password_hasher.hash(password)

    def check_password(self, password: str) -> bool:
        try:
            return _password_hasher.verify(self.password_hash, password)
        except (VerifyMismatchError, ValueError):
            return False

    @property
    def is_active_user(self) -> bool:
        return bool(self.is_active)

    def has_role(self, *roles: str) -> bool:
        return self.role in roles


class ApiToken(db.Model):
    __tablename__ = "api_tokens"

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    user_id = db.Column(
        db.String(36), db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name = db.Column(db.String(120), nullable=False)
    token_prefix = db.Column(db.String(16), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    scopes = db.Column(db.JSON, nullable=False, default=list)
    expires_at = db.Column(db.DateTime(timezone=True))
    revoked_at = db.Column(db.DateTime(timezone=True))
    last_used_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    user = db.relationship("User", back_populates="api_tokens")


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    actor_user_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(80), nullable=False)
    resource_type = db.Column(db.String(60), nullable=False)
    resource_id = db.Column(db.String(64))
    ip_hash = db.Column(db.String(64))
    meta = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class DataSource(db.Model):
    __tablename__ = "data_sources"

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    name = db.Column(db.String(200), nullable=False)
    source_type = db.Column(db.String(40), nullable=False)
    url = db.Column(db.String(500), nullable=False)
    country_codes = db.Column(db.JSON, nullable=False, default=list)
    categories = db.Column(db.JSON, nullable=False, default=list)
    access_method = db.Column(db.String(80), nullable=False, default="public_web")
    license_terms = db.Column(db.Text)
    reliability_notes = db.Column(db.Text)
    last_checked_at = db.Column(db.DateTime(timezone=True))
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    claims = db.relationship("StationClaim", back_populates="source")


class Region(db.Model):
    __tablename__ = "regions"
    __table_args__ = (db.UniqueConstraint("country_code", "code", name="uq_region_code"),)

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    country_code = db.Column(db.String(2), nullable=False, default="TN", index=True)
    code = db.Column(db.String(20), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    level = db.Column(db.String(20), nullable=False, default="governorate")
    parent_id = db.Column(db.String(36), db.ForeignKey("regions.id"))


class Station(TimestampMixin, db.Model):
    __tablename__ = "stations"
    __table_args__ = (
        db.Index("ix_stations_country_type_status", "country_code", "station_type", "status"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    slug = db.Column(db.String(160), nullable=False, unique=True, index=True)
    name = db.Column(db.String(200), nullable=False, index=True)
    name_ar = db.Column(db.String(200))
    name_fr = db.Column(db.String(200))
    station_type = db.Column(db.String(20), nullable=False, default="other")
    country_code = db.Column(db.String(2), nullable=False, default="TN")
    website_url = db.Column(db.String(500))
    description = db.Column(db.Text)
    headquarters = db.Column(db.String(200))
    status = db.Column(db.String(20), nullable=False, default="unknown")
    first_seen_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_verified_at = db.Column(db.DateTime(timezone=True))

    aliases = db.relationship("StationAlias", back_populates="station", cascade="all, delete-orphan")
    claims = db.relationship("StationClaim", back_populates="station", cascade="all, delete-orphan")
    regions = db.relationship("StationRegion", back_populates="station", cascade="all, delete-orphan")
    languages = db.relationship("StationLanguage", back_populates="station", cascade="all, delete-orphan")


class StationAlias(db.Model):
    __tablename__ = "station_aliases"
    __table_args__ = (db.UniqueConstraint("station_id", "alias", "language_code", name="uq_station_alias"),)

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    station_id = db.Column(db.String(36), db.ForeignKey("stations.id", ondelete="CASCADE"), nullable=False, index=True)
    alias = db.Column(db.String(200), nullable=False)
    language_code = db.Column(db.String(10), nullable=False, default="und")
    alias_type = db.Column(db.String(20), nullable=False, default="alternate")
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"))
    station = db.relationship("Station", back_populates="aliases")


class StationClaim(db.Model):
    __tablename__ = "station_field_claims"
    __table_args__ = (
        db.Index("ix_station_claims_station_field", "station_id", "field_name"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    station_id = db.Column(db.String(36), db.ForeignKey("stations.id", ondelete="CASCADE"), nullable=False)
    field_name = db.Column(db.String(60), nullable=False)
    value = db.Column(db.JSON, nullable=False)
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"), nullable=False)
    source_url = db.Column(db.String(500))
    origin = db.Column(db.String(20), nullable=False, default="source_reported")
    verification_status = db.Column(db.String(20), nullable=False, default="unverified")
    confidence = db.Column(db.Float)
    checked_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    station = db.relationship("Station", back_populates="claims")
    source = db.relationship("DataSource", back_populates="claims")


class StationRegion(db.Model):
    __tablename__ = "station_regions"

    station_id = db.Column(db.String(36), db.ForeignKey("stations.id", ondelete="CASCADE"), primary_key=True)
    region_id = db.Column(db.String(36), db.ForeignKey("regions.id"), primary_key=True)
    coverage_type = db.Column(db.String(30), nullable=False, default="served")
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"))
    status = db.Column(db.String(20), nullable=False, default="source_reported")

    station = db.relationship("Station", back_populates="regions")
    region = db.relationship("Region")


class StationLanguage(db.Model):
    __tablename__ = "station_languages"

    station_id = db.Column(db.String(36), db.ForeignKey("stations.id", ondelete="CASCADE"), primary_key=True)
    language_code = db.Column(db.String(10), primary_key=True)
    usage_role = db.Column(db.String(20), nullable=False, default="primary")
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"))

    station = db.relationship("Station", back_populates="languages")


class AudioFile(TimestampMixin, db.Model):
    __tablename__ = "audio_files"

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    owner_user_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False, index=True)
    station_id = db.Column(db.String(36), db.ForeignKey("stations.id"), nullable=False, index=True)
    storage_backend = db.Column(db.String(20), nullable=False, default="local")
    storage_bucket = db.Column(db.String(120), nullable=False, default="")
    storage_key = db.Column(db.String(500), nullable=False, unique=True)
    original_filename = db.Column(db.String(255), nullable=False)
    mime_type = db.Column(db.String(100), nullable=False)
    format = db.Column(db.String(20), nullable=False)
    size_bytes = db.Column(db.BigInteger, nullable=False)
    sha256 = db.Column(db.String(64))
    duration_ms = db.Column(db.Integer)
    sample_rate = db.Column(db.Integer)
    channels = db.Column(db.Integer)
    source_type = db.Column(db.String(30), nullable=False, default="upload")
    rights_attested = db.Column(db.Boolean, nullable=False, default=False)
    rights_notes = db.Column(db.Text)
    retention_until = db.Column(db.DateTime(timezone=True), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="awaiting_upload", index=True)
    uploaded_at = db.Column(db.DateTime(timezone=True))
    validated_at = db.Column(db.DateTime(timezone=True))

    owner = db.relationship("User")
    station = db.relationship("Station")


class Broadcast(TimestampMixin, db.Model):
    __tablename__ = "broadcasts"
    __table_args__ = (
        db.Index("ix_broadcasts_station_date", "station_id", "broadcast_date"),
        db.Index("ix_broadcasts_visibility_date", "visibility", "broadcast_date"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    station_id = db.Column(db.String(36), db.ForeignKey("stations.id"), nullable=False)
    audio_file_id = db.Column(db.String(36), db.ForeignKey("audio_files.id"), nullable=False, index=True)
    title = db.Column(db.String(300), nullable=False, default="Untitled broadcast")
    description = db.Column(db.Text)
    broadcast_date = db.Column(db.Date)
    broadcast_time = db.Column(db.Time)
    timezone = db.Column(db.String(64), nullable=False, default="Africa/Tunis")
    source_note = db.Column(db.String(500))
    format = db.Column(db.String(60))
    content_category = db.Column(db.String(60))
    visibility = db.Column(db.String(20), nullable=False, default="private")
    created_by = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False)

    station = db.relationship("Station")
    audio_file = db.relationship("AudioFile")
    creator = db.relationship("User")
    transcripts = db.relationship("Transcript", back_populates="broadcast", cascade="all, delete-orphan")
    topics = db.relationship("BroadcastTopic", back_populates="broadcast", cascade="all, delete-orphan")
    keywords = db.relationship("BroadcastKeyword", back_populates="broadcast", cascade="all, delete-orphan")
    summaries = db.relationship("BroadcastSummary", back_populates="broadcast", cascade="all, delete-orphan")
    mentions = db.relationship("EntityMention", back_populates="broadcast", cascade="all, delete-orphan")
    languages = db.relationship("BroadcastLanguage", back_populates="broadcast", cascade="all, delete-orphan")
    participants = db.relationship("BroadcastParticipant", back_populates="broadcast", cascade="all, delete-orphan")


class ProcessingJob(TimestampMixin, db.Model):
    __tablename__ = "processing_jobs"
    __table_args__ = (
        db.UniqueConstraint("requested_by", "idempotency_key", name="uq_job_idempotency"),
        db.Index("ix_jobs_status_next", "status", "next_attempt_at"),
        db.Index("ix_jobs_lease", "lease_expires_at"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    job_type = db.Column(db.String(30), nullable=False, default="transcribe")
    audio_file_id = db.Column(db.String(36), db.ForeignKey("audio_files.id"), nullable=False, index=True)
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id"), nullable=False, index=True)
    requested_by = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False, index=True)
    idempotency_key = db.Column(db.String(200))
    options = db.Column(db.JSON, nullable=False, default=dict)
    status = db.Column(db.String(20), nullable=False, default="queued", index=True)
    progress_pct = db.Column(db.Integer, nullable=False, default=0)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    max_attempts = db.Column(db.Integer, nullable=False, default=3)
    next_attempt_at = db.Column(db.DateTime(timezone=True))
    blocked_reason = db.Column(db.String(60))
    locked_by = db.Column(db.String(120))
    locked_at = db.Column(db.DateTime(timezone=True))
    lease_expires_at = db.Column(db.DateTime(timezone=True))
    last_heartbeat_at = db.Column(db.DateTime(timezone=True))
    cancel_requested_at = db.Column(db.DateTime(timezone=True))
    started_at = db.Column(db.DateTime(timezone=True))
    completed_at = db.Column(db.DateTime(timezone=True))
    error_code = db.Column(db.String(60))
    error_message = db.Column(db.Text)
    failure_class = db.Column(db.String(20))

    audio_file = db.relationship("AudioFile")
    broadcast = db.relationship("Broadcast")
    requester = db.relationship("User")
    events = db.relationship("JobEvent", back_populates="job", cascade="all, delete-orphan", order_by="JobEvent.created_at")
    model_runs = db.relationship("ModelRun", back_populates="job", cascade="all, delete-orphan")


class JobEvent(db.Model):
    __tablename__ = "job_events"
    __table_args__ = (db.Index("ix_job_events_job_time", "job_id", "created_at"),)

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    job_id = db.Column(db.String(36), db.ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False)
    from_status = db.Column(db.String(20))
    to_status = db.Column(db.String(20), nullable=False)
    attempt = db.Column(db.Integer, nullable=False, default=0)
    message = db.Column(db.String(500))
    meta = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    job = db.relationship("ProcessingJob", back_populates="events")


class ModelRun(db.Model):
    __tablename__ = "model_runs"
    __table_args__ = (db.Index("ix_model_runs_job", "job_id"),)

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    job_id = db.Column(db.String(36), db.ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=True)
    stage = db.Column(db.String(30), nullable=False, default="asr")
    provider = db.Column(db.String(60), nullable=False)
    model_name = db.Column(db.String(200), nullable=False)
    model_version = db.Column(db.String(80), nullable=False)
    model_revision = db.Column(db.String(120))
    config = db.Column(db.JSON, nullable=False, default=dict)
    started_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    finished_at = db.Column(db.DateTime(timezone=True))
    processing_ms = db.Column(db.Integer)
    gpu_type = db.Column(db.String(40))
    billable_seconds = db.Column(db.Float)
    estimated_cost_usd = db.Column(db.Float)
    status = db.Column(db.String(20), nullable=False, default="running")
    error_message = db.Column(db.Text)

    job = db.relationship("ProcessingJob", back_populates="model_runs")


class Transcript(db.Model):
    __tablename__ = "transcripts"
    __table_args__ = (
        db.UniqueConstraint("broadcast_id", "job_id", name="uq_transcript_broadcast_job"),
        db.Index("ix_transcripts_broadcast_primary", "broadcast_id", "is_primary"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=False)
    job_id = db.Column(db.String(36), db.ForeignKey("processing_jobs.id", ondelete="CASCADE"), nullable=False)
    model_run_id = db.Column(db.String(36), db.ForeignKey("model_runs.id"), nullable=False)
    language_code = db.Column(db.String(10))
    is_primary = db.Column(db.Boolean, nullable=False, default=True)
    superseded_by_id = db.Column(db.String(36), db.ForeignKey("transcripts.id"))
    full_text = db.Column(db.Text, nullable=False, default="")
    word_count = db.Column(db.Integer, nullable=False, default=0)
    duration_ms = db.Column(db.Integer)
    avg_confidence = db.Column(db.Float)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    broadcast = db.relationship("Broadcast", back_populates="transcripts")
    segments = db.relationship(
        "TranscriptSegment", back_populates="transcript", cascade="all, delete-orphan", order_by="TranscriptSegment.seq"
    )
    model_run = db.relationship("ModelRun")


class TranscriptSegment(db.Model):
    __tablename__ = "transcript_segments"
    __table_args__ = (
        db.UniqueConstraint("transcript_id", "seq", name="uq_segment_seq"),
        db.Index("ix_segments_transcript_start", "transcript_id", "start_ms"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    transcript_id = db.Column(db.String(36), db.ForeignKey("transcripts.id", ondelete="CASCADE"), nullable=False)
    seq = db.Column(db.Integer, nullable=False)
    start_ms = db.Column(db.Integer, nullable=False)
    end_ms = db.Column(db.Integer, nullable=False)
    text = db.Column(db.Text, nullable=False)
    normalized_text = db.Column(db.Text)
    speaker_label = db.Column(db.String(30))
    language_code = db.Column(db.String(10))
    confidence = db.Column(db.Float)
    words = db.Column(db.JSON)
    timestamp_source = db.Column(db.String(20), nullable=False, default="model")

    transcript = db.relationship("Transcript", back_populates="segments")
    mentions = db.relationship("EntityMention", back_populates="segment", cascade="all, delete-orphan")


# ---------------------------------------------------------------------------
# Phase 5: deterministic broadcast intelligence
# ---------------------------------------------------------------------------


class Topic(db.Model):
    __tablename__ = "topics"

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    parent_id = db.Column(db.String(36), db.ForeignKey("topics.id"))
    slug = db.Column(db.String(120), nullable=False, unique=True, index=True)
    name_en = db.Column(db.String(160), nullable=False)
    name_ar = db.Column(db.String(160))
    name_fr = db.Column(db.String(160))
    description = db.Column(db.Text)
    keywords = db.Column(db.JSON, nullable=False, default=list)
    taxonomy_version = db.Column(db.String(20), nullable=False, default="1")
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class BroadcastTopic(db.Model):
    __tablename__ = "broadcast_topics"
    __table_args__ = (
        db.UniqueConstraint("broadcast_id", "topic_id", "method", name="uq_broadcast_topic_method"),
        db.Index("ix_broadcast_topics_topic_score", "topic_id", "score"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=False, index=True)
    topic_id = db.Column(db.String(36), db.ForeignKey("topics.id", ondelete="CASCADE"), nullable=False)
    score = db.Column(db.Float, nullable=False, default=0.0)
    method = db.Column(db.String(40), nullable=False, default="keyword-v1")
    model_run_id = db.Column(db.String(36), db.ForeignKey("model_runs.id"))
    verification_status = db.Column(db.String(20), nullable=False, default="auto_extracted")
    evidence_segment_ids = db.Column(db.JSON, nullable=False, default=list)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    broadcast = db.relationship("Broadcast", back_populates="topics")
    topic = db.relationship("Topic")


class BroadcastKeyword(db.Model):
    __tablename__ = "broadcast_keywords"
    __table_args__ = (
        db.UniqueConstraint("broadcast_id", "normalized_keyword", "method", name="uq_broadcast_keyword_method"),
        db.Index("ix_broadcast_keywords_keyword", "normalized_keyword"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=False, index=True)
    keyword = db.Column(db.String(160), nullable=False)
    normalized_keyword = db.Column(db.String(160), nullable=False)
    score = db.Column(db.Float, nullable=False, default=0.0)
    method = db.Column(db.String(40), nullable=False, default="frequency-v1")
    model_run_id = db.Column(db.String(36), db.ForeignKey("model_runs.id"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    broadcast = db.relationship("Broadcast", back_populates="keywords")


class BroadcastSummary(db.Model):
    __tablename__ = "broadcast_summaries"
    __table_args__ = (
        db.UniqueConstraint("broadcast_id", "summary_type", "method", name="uq_broadcast_summary_method"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=False, index=True)
    summary_type = db.Column(db.String(20), nullable=False)  # short|detailed|key_points
    language_code = db.Column(db.String(10))
    content = db.Column(db.JSON, nullable=False, default=dict)
    method = db.Column(db.String(40), nullable=False, default="extractive-v1")
    model_run_id = db.Column(db.String(36), db.ForeignKey("model_runs.id"))
    is_ai_generated = db.Column(db.Boolean, nullable=False, default=False)
    verification_status = db.Column(db.String(20), nullable=False, default="auto_extracted")
    generated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    broadcast = db.relationship("Broadcast", back_populates="summaries")


class BroadcastLanguage(db.Model):
    __tablename__ = "broadcast_languages"
    __table_args__ = (
        db.UniqueConstraint("broadcast_id", "language_code", "method", name="uq_broadcast_language_method"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=False, index=True)
    language_code = db.Column(db.String(16), nullable=False)
    share = db.Column(db.Float, nullable=False, default=0.0)
    method = db.Column(db.String(40), nullable=False, default="script-estimate-v1")
    model_run_id = db.Column(db.String(36), db.ForeignKey("model_runs.id"))

    broadcast = db.relationship("Broadcast", back_populates="languages")


class Entity(TimestampMixin, db.Model):
    __tablename__ = "entities"

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    entity_type = db.Column(db.String(30), nullable=False, default="other", index=True)
    canonical_name = db.Column(db.String(240), nullable=False, index=True)
    name_ar = db.Column(db.String(240))
    name_fr = db.Column(db.String(240))
    country_code = db.Column(db.String(2), index=True)
    website_url = db.Column(db.String(500))
    description = db.Column(db.Text)
    verification_status = db.Column(db.String(20), nullable=False, default="unverified")
    merged_into_id = db.Column(db.String(36), db.ForeignKey("entities.id"))

    aliases = db.relationship("EntityAlias", back_populates="entity", cascade="all, delete-orphan")
    mentions = db.relationship("EntityMention", back_populates="entity")


class EntityAlias(db.Model):
    __tablename__ = "entity_aliases"
    __table_args__ = (db.UniqueConstraint("entity_id", "alias", "language_code", name="uq_entity_alias"),)

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    entity_id = db.Column(db.String(36), db.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False, index=True)
    alias = db.Column(db.String(240), nullable=False, index=True)
    language_code = db.Column(db.String(10), nullable=False, default="und")
    alias_type = db.Column(db.String(20), nullable=False, default="alternate")
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"))
    entity = db.relationship("Entity", back_populates="aliases")


class EntityMention(db.Model):
    __tablename__ = "entity_mentions"
    __table_args__ = (
        db.Index("ix_entity_mentions_entity", "entity_id"),
        db.Index("ix_entity_mentions_broadcast", "broadcast_id"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    entity_id = db.Column(db.String(36), db.ForeignKey("entities.id"), nullable=True)
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=False)
    transcript_segment_id = db.Column(db.String(36), db.ForeignKey("transcript_segments.id", ondelete="CASCADE"), nullable=False)
    surface_text = db.Column(db.String(240), nullable=False)
    start_char = db.Column(db.Integer)
    end_char = db.Column(db.Integer)
    mention_type = db.Column(db.String(20), nullable=False, default="incidental")
    extraction_method = db.Column(db.String(40), nullable=False, default="gazetteer-v1")
    confidence = db.Column(db.Float)
    model_run_id = db.Column(db.String(36), db.ForeignKey("model_runs.id"))
    verification_status = db.Column(db.String(20), nullable=False, default="auto_extracted")
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    entity = db.relationship("Entity", back_populates="mentions")
    broadcast = db.relationship("Broadcast", back_populates="mentions")
    segment = db.relationship("TranscriptSegment", back_populates="mentions")


# ---------------------------------------------------------------------------
# Phase 6: evidence-backed ecosystem, experts and collaboration
# ---------------------------------------------------------------------------


class BroadcastParticipant(db.Model):
    """A person who actually took part in a broadcast (not an incidental mention)."""

    __tablename__ = "broadcast_participants"
    __table_args__ = (
        db.UniqueConstraint("broadcast_id", "person_id", "role", name="uq_broadcast_participant_role"),
        db.CheckConstraint(
            "evidence_segment_id IS NOT NULL OR source_id IS NOT NULL",
            name="ck_participant_has_evidence",
        ),
        db.Index("ix_broadcast_participants_person", "person_id"),
        db.Index("ix_broadcast_participants_broadcast", "broadcast_id"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"), nullable=False)
    person_id = db.Column(db.String(36), db.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False)
    role = db.Column(db.String(20), nullable=False)  # host|presenter|guest|interviewee|expert|other
    evidence_segment_id = db.Column(db.String(36), db.ForeignKey("transcript_segments.id", ondelete="CASCADE"))
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"))
    verification_status = db.Column(db.String(20), nullable=False, default="unverified")
    confidence = db.Column(db.Float)
    model_run_id = db.Column(db.String(36), db.ForeignKey("model_runs.id"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    broadcast = db.relationship("Broadcast", back_populates="participants")
    person = db.relationship("Entity")
    segment = db.relationship("TranscriptSegment")
    source = db.relationship("DataSource")


class PersonExpertise(db.Model):
    """Verified, evidence-backed expertise. Never inferred from a single mention."""

    __tablename__ = "person_expertise"
    __table_args__ = (
        db.CheckConstraint(
            "topic_id IS NOT NULL OR (keyword IS NOT NULL AND keyword <> '')",
            name="ck_expertise_has_topic_or_keyword",
        ),
        db.CheckConstraint(
            "evidence_segment_id IS NOT NULL OR source_id IS NOT NULL",
            name="ck_expertise_has_evidence",
        ),
        db.Index("ix_person_expertise_person", "person_id"),
        db.Index("ix_person_expertise_topic", "topic_id"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    person_id = db.Column(db.String(36), db.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False)
    topic_id = db.Column(db.String(36), db.ForeignKey("topics.id"))
    keyword = db.Column(db.String(160))
    evidence_segment_id = db.Column(db.String(36), db.ForeignKey("transcript_segments.id", ondelete="CASCADE"))
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"))
    verification_status = db.Column(db.String(20), nullable=False, default="verified")
    confidence = db.Column(db.Float)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    person = db.relationship("Entity")
    topic = db.relationship("Topic")
    segment = db.relationship("TranscriptSegment")
    source = db.relationship("DataSource")


class EntityRelationship(db.Model):
    """Evidence-backed edge between two entities; never inferred from a bare mention."""

    __tablename__ = "entity_relationships"
    __table_args__ = (
        db.CheckConstraint("source_entity_id <> target_entity_id", name="ck_relationship_distinct_entities"),
        db.CheckConstraint(
            "evidence_broadcast_id IS NOT NULL OR evidence_segment_id IS NOT NULL OR source_id IS NOT NULL",
            name="ck_relationship_has_evidence",
        ),
        db.Index("ix_entity_relationships_source", "source_entity_id"),
        db.Index("ix_entity_relationships_target", "target_entity_id"),
        db.Index("ix_entity_relationships_type", "relationship_type"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    source_entity_id = db.Column(db.String(36), db.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False)
    target_entity_id = db.Column(db.String(36), db.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False)
    relationship_type = db.Column(db.String(60), nullable=False)
    evidence_broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"))
    evidence_segment_id = db.Column(db.String(36), db.ForeignKey("transcript_segments.id", ondelete="CASCADE"))
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"))
    description = db.Column(db.Text)
    valid_from = db.Column(db.Date)
    valid_to = db.Column(db.Date)
    confidence = db.Column(db.Float)
    verification_status = db.Column(db.String(20), nullable=False, default="unverified")
    method = db.Column(db.String(40), nullable=False, default="manual-v1")
    model_run_id = db.Column(db.String(36), db.ForeignKey("model_runs.id"))
    created_by = db.Column(db.String(36), db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    source_entity = db.relationship("Entity", foreign_keys=[source_entity_id])
    target_entity = db.relationship("Entity", foreign_keys=[target_entity_id])
    evidence_broadcast = db.relationship("Broadcast")
    evidence_segment = db.relationship("TranscriptSegment")
    source = db.relationship("DataSource")
    creator = db.relationship("User")


class CollaborationRecommendation(TimestampMixin, db.Model):
    """Rule-based suggestions; never confirmed partnerships."""

    __tablename__ = "collaboration_recommendations"
    __table_args__ = (
        db.CheckConstraint(
            "(recommendation_type = 'station_org' AND source_station_id IS NOT NULL AND target_station_id IS NULL AND target_entity_id IS NOT NULL) OR "
            "(recommendation_type = 'station_station' AND source_station_id IS NOT NULL AND target_station_id IS NOT NULL AND target_entity_id IS NULL) OR "
            "(recommendation_type IN ('expert_station', 'brand_station') AND source_station_id IS NULL AND target_station_id IS NOT NULL AND target_entity_id IS NOT NULL)",
            name="ck_recommendation_target_shape",
        ),
        db.Index("ix_recommendations_status_type", "status", "recommendation_type"),
        db.Index("ix_recommendations_source_station", "source_station_id"),
        db.Index("ix_recommendations_target_station", "target_station_id"),
        db.Index("ix_recommendations_target_entity", "target_entity_id"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    recommendation_type = db.Column(db.String(30), nullable=False)  # station_org|station_station|expert_station|brand_station
    source_station_id = db.Column(db.String(36), db.ForeignKey("stations.id"))
    target_station_id = db.Column(db.String(36), db.ForeignKey("stations.id"))
    target_entity_id = db.Column(db.String(36), db.ForeignKey("entities.id"))
    title = db.Column(db.String(300), nullable=False)
    score = db.Column(db.Float, nullable=False, default=0.0)
    score_breakdown = db.Column(db.JSON, nullable=False, default=dict)
    rationale = db.Column(db.Text, nullable=False, default="")
    algorithm_version = db.Column(db.String(40), nullable=False, default="collaboration-rules-v1")
    status = db.Column(db.String(20), nullable=False, default="suggested", index=True)
    generated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime(timezone=True))
    reviewed_by = db.Column(db.String(36), db.ForeignKey("users.id"))
    reviewed_at = db.Column(db.DateTime(timezone=True))
    review_note = db.Column(db.Text)

    source_station = db.relationship("Station", foreign_keys=[source_station_id])
    target_station = db.relationship("Station", foreign_keys=[target_station_id])
    target_entity = db.relationship("Entity")
    reviewer = db.relationship("User")
    evidence = db.relationship(
        "RecommendationEvidence",
        back_populates="recommendation",
        cascade="all, delete-orphan",
        order_by="RecommendationEvidence.created_at",
    )


class RecommendationEvidence(db.Model):
    __tablename__ = "recommendation_evidence"
    __table_args__ = (
        db.CheckConstraint(
            "broadcast_id IS NOT NULL OR transcript_segment_id IS NOT NULL OR entity_id IS NOT NULL",
            name="ck_recommendation_evidence_ref",
        ),
        db.Index("ix_recommendation_evidence_recommendation", "recommendation_id"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    recommendation_id = db.Column(
        db.String(36), db.ForeignKey("collaboration_recommendations.id", ondelete="CASCADE"), nullable=False
    )
    broadcast_id = db.Column(db.String(36), db.ForeignKey("broadcasts.id", ondelete="CASCADE"))
    transcript_segment_id = db.Column(db.String(36), db.ForeignKey("transcript_segments.id", ondelete="CASCADE"))
    entity_id = db.Column(db.String(36), db.ForeignKey("entities.id", ondelete="SET NULL"))
    evidence_type = db.Column(db.String(40), nullable=False)
    weight = db.Column(db.Float, nullable=False, default=1.0)
    note = db.Column(db.String(600))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    recommendation = db.relationship("CollaborationRecommendation", back_populates="evidence")
    broadcast = db.relationship("Broadcast")
    segment = db.relationship("TranscriptSegment")
    entity = db.relationship("Entity")


class Collaboration(TimestampMixin, db.Model):
    """A manually recorded, confirmed or proposed collaboration (distinct from recommendations)."""

    __tablename__ = "collaborations"
    __table_args__ = (
        db.CheckConstraint(
            "(partner_station_id IS NOT NULL AND partner_entity_id IS NULL) OR "
            "(partner_station_id IS NULL AND partner_entity_id IS NOT NULL)",
            name="ck_collaboration_one_partner",
        ),
        db.Index("ix_collaborations_station_status", "station_id", "status"),
        db.Index("ix_collaborations_partner_station", "partner_station_id"),
        db.Index("ix_collaborations_partner_entity", "partner_entity_id"),
    )

    id = db.Column(db.String(36), primary_key=True, default=new_id)
    collaboration_type = db.Column(db.String(30), nullable=False, default="programme")
    station_id = db.Column(db.String(36), db.ForeignKey("stations.id"), nullable=False)
    partner_station_id = db.Column(db.String(36), db.ForeignKey("stations.id"))
    partner_entity_id = db.Column(db.String(36), db.ForeignKey("entities.id"))
    title = db.Column(db.String(300), nullable=False)
    description = db.Column(db.Text)
    status = db.Column(db.String(20), nullable=False, default="proposed", index=True)
    started_at = db.Column(db.Date)
    ended_at = db.Column(db.Date)
    source_id = db.Column(db.String(36), db.ForeignKey("data_sources.id"))
    evidence_url = db.Column(db.String(500))
    verification_status = db.Column(db.String(20), nullable=False, default="unverified")
    created_by = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False)

    station = db.relationship("Station", foreign_keys=[station_id])
    partner_station = db.relationship("Station", foreign_keys=[partner_station_id])
    partner_entity = db.relationship("Entity")
    source = db.relationship("DataSource")
    creator = db.relationship("User")
