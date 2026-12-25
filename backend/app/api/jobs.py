from __future__ import annotations

from flask import Blueprint, g, request

from ..schemas import CancelIn, JobCreateIn, parse_body
from ..security import auth_required
from ..services import jobs as job_service
from . import ok, page_meta


bp = Blueprint("jobs", __name__, url_prefix="/api/v1")


@bp.post("/jobs")
@auth_required()
def create_job():
    payload = parse_body(JobCreateIn, request.get_json(silent=True) or {})
    idem = request.headers.get("Idempotency-Key") or request.args.get("idempotency_key")
    job, created = job_service.create_job(g.user, payload, idem)
    job = job_service.get_job_for_user(job.id, g.user)
    return ok({"job": job_service.serialize_job(job, detail=True), "created": created}, status=202 if created else 200)


@bp.get("/jobs")
@auth_required()
def list_jobs():
    status = request.args.get("status")
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 100)
    offset = max(request.args.get("offset", default=0, type=int), 0)
    jobs, total = job_service.list_jobs(g.user, status=status, limit=limit, offset=offset)
    return ok([job_service.serialize_job(j) for j in jobs], meta=page_meta(total, limit, offset))


@bp.get("/jobs/<job_id>")
@auth_required()
def get_job(job_id: str):
    job = job_service.get_job_for_user(job_id, g.user)
    return ok(job_service.serialize_job(job, detail=True))


@bp.post("/jobs/<job_id>/cancel")
@auth_required()
def cancel_job(job_id: str):
    job = job_service.get_job_for_user(job_id, g.user)
    payload = parse_body(CancelIn, request.get_json(silent=True) or {})
    job = job_service.cancel_job(job, g.user, payload.reason)
    return ok(job_service.serialize_job(job, detail=True))


@bp.post("/jobs/<job_id>/retry")
@auth_required()
def retry_job(job_id: str):
    job = job_service.get_job_for_user(job_id, g.user)
    job = job_service.retry_job(job, g.user)
    return ok(job_service.serialize_job(job, detail=True))
