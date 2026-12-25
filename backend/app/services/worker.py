from __future__ import annotations

import tempfile
import time
import uuid
from datetime import timedelta
from pathlib import Path

from flask import current_app
from sqlalchemy import or_, select

from ..analysis import ANALYSIS_METHOD, analyze_broadcast
from ..asr import ASRError, ASRUnavailable, AudioProcessingError, get_asr_adapter, prepare_audio_for_asr, probe_audio
from ..errors import ValidationError
from ..extensions import db
from ..models import AudioFile, ModelRun, ProcessingJob, Transcript, TranscriptSegment, utcnow
from ..storage import StorageError, get_storage
from .jobs import job_event


class AudioRejected(Exception):
    pass


def _lease_expired(job: ProcessingJob, now) -> bool:
    if not job.lease_expires_at:
        return False
    expires = job.lease_expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=now.tzinfo)
    return expires < now


def requeue_expired_jobs(now=None) -> int:
    now = now or utcnow()
    jobs = list(
        db.session.scalars(
            select(ProcessingJob).where(
                ProcessingJob.status.in_(["processing", "transcribing", "analyzing"]),
                ProcessingJob.lease_expires_at.is_not(None),
            )
        )
    )
    count = 0
    for job in jobs:
        if not _lease_expired(job, now):
            continue
        old = job.status
        job.locked_by = None
        job.locked_at = None
        job.lease_expires_at = None
        if job.attempts >= job.max_attempts:
            job.status = "failed"
            job.failure_class = "permanent"
            job.error_code = "lease_expired"
            job.error_message = "Worker lease expired and retry limit was exhausted."
            job.completed_at = now
            job_event(job, old, "failed", job.error_message)
        else:
            job.status = "queued"
            job.error_code = "lease_expired"
            job.error_message = "Worker lease expired; job returned to queue."
            job.next_attempt_at = now
            job_event(job, old, "queued", job.error_message)
        count += 1
    if count:
        db.session.commit()
    return count


def claim_next_job(worker_id: str) -> ProcessingJob | None:
    now = utcnow()
    stmt = (
        select(ProcessingJob)
        .where(
            ProcessingJob.status == "queued",
            or_(ProcessingJob.next_attempt_at.is_(None), ProcessingJob.next_attempt_at <= now),
        )
        .order_by(ProcessingJob.created_at.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = db.session.scalar(stmt)
    if job is None:
        return None
    old = job.status
    job.status = "processing"
    job.progress_pct = 10
    job.attempts += 1
    job.locked_by = worker_id
    job.locked_at = now
    job.lease_expires_at = now + timedelta(seconds=int(current_app.config["WORKER_LEASE_SECONDS"]))
    job.last_heartbeat_at = now
    job.started_at = job.started_at or now
    job.blocked_reason = None
    job.error_code = None
    job.error_message = None
    job.failure_class = None
    job_event(job, old, "processing", f"Claimed by worker {worker_id}.")
    db.session.commit()
    return job


def _permanent_fail(job: ProcessingJob, code: str, message: str) -> ProcessingJob:
    old = job.status
    job.status = "failed"
    job.failure_class = "permanent"
    job.error_code = code
    job.error_message = message[:2000]
    job.completed_at = utcnow()
    job.locked_by = None
    job.lease_expires_at = None
    job_event(job, old, "failed", job.error_message)
    db.session.commit()
    return job


def _retry_or_fail(job: ProcessingJob, code: str, message: str) -> ProcessingJob:
    if job.attempts >= job.max_attempts:
        return _permanent_fail(job, code, message)
    old = job.status
    job.status = "queued"
    job.error_code = code
    job.error_message = message[:2000]
    job.failure_class = "transient"
    job.next_attempt_at = utcnow() + timedelta(seconds=60 * (2 ** max(0, job.attempts - 1)))
    job.locked_by = None
    job.locked_at = None
    job.lease_expires_at = None
    job_event(job, old, "queued", f"Transient failure: {message}"[:500])
    db.session.commit()
    return job


def _block_unavailable(job: ProcessingJob, message: str) -> ProcessingJob:
    old = job.status
    job.status = "queued"
    job.blocked_reason = "asr_unavailable"
    job.error_code = "asr_unavailable"
    job.error_message = message[:2000]
    job.failure_class = "transient"
    job.next_attempt_at = utcnow() + timedelta(hours=1)
    job.attempts = max(0, job.attempts - 1)
    job.locked_by = None
    job.locked_at = None
    job.lease_expires_at = None
    job_event(job, old, "queued", "ASR provider unavailable; job kept queued."[:500])
    db.session.commit()
    return job


def _set_progress(job: ProcessingJob, status: str, progress: int, message: str | None = None) -> None:
    old = job.status
    job.status = status
    job.progress_pct = progress
    job_event(job, old, status, message)
    db.session.commit()


def process_claimed_job(job_id: str, worker_id: str) -> ProcessingJob:
    job = db.session.get(ProcessingJob, job_id)
    if job is None:
        raise ValidationError("Job not found.")
    if job.locked_by != worker_id:
        raise ValidationError("Job is not leased by this worker.")
    if job.cancel_requested_at is not None:
        old = job.status
        job.status = "cancelled"
        job.completed_at = utcnow()
        job.locked_by = None
        job_event(job, old, "cancelled", "Cancellation honoured before processing.")
        db.session.commit()
        return job

    audio = db.session.get(AudioFile, job.audio_file_id)
    if audio is None:
        return _permanent_fail(job, "audio_missing", "Audio record no longer exists.")

    storage = get_storage()
    adapter = get_asr_adapter()
    model_run: ModelRun | None = None
    tmp_ctx = tempfile.TemporaryDirectory(prefix="tuniradio-")
    try:
        tmpdir = Path(tmp_ctx.name)
        source = tmpdir / f"source.{audio.format or 'bin'}"
        try:
            storage.download_to(audio.storage_key, source)
        except StorageError as exc:
            raise AudioRejected(f"Could not download original audio: {exc}") from exc
        actual_size = source.stat().st_size
        if actual_size == 0:
            raise AudioRejected("Downloaded audio is empty.")
        if actual_size > int(current_app.config["MAX_AUDIO_BYTES"]):
            raise AudioRejected("Audio exceeds the configured size limit.")
        probe = probe_audio(source, audio.format)
        if probe.duration_ms is not None and probe.duration_ms > int(current_app.config["MAX_AUDIO_DURATION_SECONDS"]) * 1000:
            raise AudioRejected("Audio duration exceeds the configured limit.")
        audio.duration_ms = probe.duration_ms
        audio.sample_rate = probe.sample_rate
        audio.channels = probe.channels
        audio.status = "validated"
        audio.validated_at = utcnow()
        _set_progress(job, "transcribing", 30, "Audio validated; starting speech recognition.")

        if adapter.provider == "faster_whisper":
            try:
                asr_path = prepare_audio_for_asr(source, tmpdir)
            except AudioProcessingError as exc:
                raise AudioRejected(str(exc)) from exc
        else:
            asr_path = source

        model_run = ModelRun(
            job_id=job.id,
            stage="asr",
            provider=adapter.provider,
            model_name=getattr(adapter, "model_name", "fake-asr"),
            model_version=getattr(adapter, "model_version", "1"),
            model_revision=getattr(adapter, "model_revision", None),
            config={
                "language": job.options.get("language_hint") or current_app.config.get("ASR_LANGUAGE"),
                "device": getattr(adapter, "device", None),
                "compute_type": getattr(adapter, "compute_type", None),
            },
            status="running",
        )
        db.session.add(model_run)
        db.session.commit()

        started = time.perf_counter()
        try:
            result = adapter.transcribe(
                asr_path,
                duration_ms=probe.duration_ms,
                language=job.options.get("language_hint") or current_app.config.get("ASR_LANGUAGE"),
                options=job.options or {},
            )
        except ASRUnavailable as exc:
            model_run.status = "failed"
            model_run.error_message = str(exc)[:2000]
            model_run.finished_at = utcnow()
            db.session.commit()
            return _block_unavailable(job, str(exc))
        except ASRError as exc:
            model_run.status = "failed"
            model_run.error_message = str(exc)[:2000]
            model_run.finished_at = utcnow()
            db.session.commit()
            return _retry_or_fail(job, "asr_error", str(exc))
        elapsed_ms = int((time.perf_counter() - started) * 1000)

        if result.duration_ms is not None and result.duration_ms > int(current_app.config["MAX_AUDIO_DURATION_SECONDS"]) * 1000:
            raise AudioRejected("Transcribed duration exceeds the configured limit.")
        if job.cancel_requested_at is not None:
            model_run.status = "cancelled"
            model_run.finished_at = utcnow()
            old = job.status
            job.status = "cancelled"
            job.completed_at = utcnow()
            job.locked_by = None
            db.session.commit()
            job_event(job, old, "cancelled", "Cancellation honoured after ASR.")
            db.session.commit()
            return job

        model_run.status = "completed"
        model_run.finished_at = utcnow()
        model_run.processing_ms = elapsed_ms
        model_run.billable_seconds = round(elapsed_ms / 1000, 3)
        model_run.model_revision = result.model_revision

        _set_progress(job, "analyzing", 80, "Transcript received; saving results.")
        previous = list(
            db.session.scalars(select(Transcript).where(Transcript.broadcast_id == job.broadcast_id, Transcript.is_primary.is_(True)))
        )
        for old_transcript in previous:
            old_transcript.is_primary = False
        transcript = Transcript(
            broadcast_id=job.broadcast_id,
            job_id=job.id,
            model_run_id=model_run.id,
            language_code=result.language_code or job.options.get("language_hint"),
            is_primary=True,
            full_text=result.full_text.strip(),
            word_count=len(result.full_text.split()),
            duration_ms=result.duration_ms or probe.duration_ms,
        )
        db.session.add(transcript)
        db.session.flush()
        seq = 0
        for seg in result.segments:
            text = (seg.text or "").strip()
            if not text:
                continue
            start_ms = max(0, int(seg.start_ms))
            end_ms = max(start_ms, int(seg.end_ms))
            db.session.add(
                TranscriptSegment(
                    transcript_id=transcript.id,
                    seq=seq,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=text,
                    normalized_text=text,
                    language_code=seg.language_code or result.language_code,
                    confidence=seg.confidence,
                    words=seg.words,
                    timestamp_source="chunk" if adapter.provider == "fake" else "model",
                )
            )
            seq += 1
        if seq == 0 and transcript.full_text:
            db.session.add(
                TranscriptSegment(
                    transcript_id=transcript.id,
                    seq=0,
                    start_ms=0,
                    end_ms=int(transcript.duration_ms or 0),
                    text=transcript.full_text,
                    normalized_text=transcript.full_text,
                    timestamp_source="chunk",
                )
            )
        analysis_run = ModelRun(
            job_id=job.id,
            stage="analysis",
            provider="deterministic",
            model_name="tuniradio-deterministic",
            model_version=ANALYSIS_METHOD,
            config={"method": ANALYSIS_METHOD},
            status="running",
        )
        db.session.add(analysis_run)
        db.session.flush()
        broadcast = db.session.get(ProcessingJob, job.id).broadcast
        analyze_started = time.perf_counter()
        analyze_broadcast(broadcast, transcript, analysis_run.id)
        analysis_run.status = "completed"
        analysis_run.finished_at = utcnow()
        analysis_run.processing_ms = int((time.perf_counter() - analyze_started) * 1000)

        old_status = "analyzing"
        job.status = "completed"
        job.progress_pct = 100
        job.completed_at = utcnow()
        job.locked_by = None
        job.locked_at = None
        job.lease_expires_at = None
        job.error_code = None
        job.error_message = None
        job.failure_class = None
        job.blocked_reason = None
        job_event(job, old_status, "completed", "Transcription saved.")
        db.session.commit()
        return job
    except AudioRejected as exc:
        db.session.rollback()
        job = db.session.get(ProcessingJob, job_id)
        if job is not None:
            audio = db.session.get(AudioFile, job.audio_file_id)
            if audio is not None:
                audio.status = "rejected"
                audio.validated_at = None
            db.session.commit()
            job = db.session.get(ProcessingJob, job_id)
            return _permanent_fail(job, "invalid_audio", str(exc))
        raise
    except Exception as exc:  # worker failures must never leave a job silently "processing"
        db.session.rollback()
        job = db.session.get(ProcessingJob, job_id)
        if job is None:
            raise
        current_app.logger.exception("Worker failed job %s", job_id)
        return _retry_or_fail(job, "worker_error", str(exc))
    finally:
        tmp_ctx.cleanup()


def run_worker_once(worker_id: str | None = None) -> dict | None:
    worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
    requeue_expired_jobs()
    job = claim_next_job(worker_id)
    if job is None:
        return None
    job = process_claimed_job(job.id, worker_id)
    return {"job_id": job.id, "status": job.status, "worker_id": worker_id}
