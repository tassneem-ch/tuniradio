from __future__ import annotations

from flask import Blueprint, g, request
from sqlalchemy import select

from ..errors import NotFoundError
from ..extensions import db
from ..models import DataSource, Region
from ..schemas import ClaimCreate, SourceCreate, StationCreate, StationUpdate, parse_body
from ..security import audit, auth_required
from ..services import stations as station_service
from . import ok, page_meta


bp = Blueprint("stations", __name__, url_prefix="/api/v1")


@bp.get("/stations")
def list_stations():
    q = request.args.get("q")
    station_type = request.args.get("type") or request.args.get("station_type")
    region = request.args.get("region")
    language = request.args.get("language")
    status = request.args.get("status")
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 100)
    offset = max(request.args.get("offset", default=0, type=int), 0)
    stations, total = station_service.list_stations(
        q=q, station_type=station_type, region=region, language=language, status=status, limit=limit, offset=offset
    )
    return ok(
        [station_service.serialize_station(s) for s in stations],
        meta=page_meta(total, limit, offset),
    )


@bp.get("/stations/<slug>")
def get_station(slug: str):
    station = station_service.get_station_by_slug(slug)
    return ok(station_service.serialize_station(station, detail=True))


@bp.post("/stations")
@auth_required("admin", "researcher")
def create_station():
    payload = parse_body(StationCreate, request.get_json(silent=True) or {})
    station = station_service.create_station(payload, actor=g.user)
    audit("station.create", "station", station.id)
    db.session.commit()
    return ok(station_service.serialize_station(station, detail=True), status=201)


@bp.patch("/stations/<slug>")
@auth_required("admin", "researcher")
def update_station(slug: str):
    station = station_service.get_station_by_slug(slug)
    payload = parse_body(StationUpdate, request.get_json(silent=True) or {})
    station = station_service.update_station(station, payload)
    audit("station.update", "station", station.id)
    db.session.commit()
    return ok(station_service.serialize_station(station, detail=True))


@bp.post("/stations/<slug>/claims")
@auth_required("admin", "researcher")
def add_claim(slug: str):
    station = station_service.get_station_by_slug(slug)
    payload = parse_body(ClaimCreate, request.get_json(silent=True) or {})
    claim = station_service.add_claim(station, payload, actor=g.user)
    audit("station.claim.create", "station", station.id, {"claim_id": claim.id})
    db.session.commit()
    station = station_service.get_station_by_slug(slug)
    return ok(station_service.serialize_station(station, detail=True), status=201)


@bp.get("/sources")
def list_sources():
    rows = list(db.session.scalars(select(DataSource).order_by(DataSource.name.asc())))
    return ok(
        [
            {
                "id": s.id,
                "name": s.name,
                "source_type": s.source_type,
                "url": s.url,
                "country_codes": s.country_codes,
                "categories": s.categories,
                "access_method": s.access_method,
                "license_terms": s.license_terms,
                "reliability_notes": s.reliability_notes,
                "last_checked_at": s.last_checked_at.isoformat() if s.last_checked_at else None,
                "is_active": s.is_active,
            }
            for s in rows
        ]
    )


@bp.post("/sources")
@auth_required("admin")
def create_source():
    payload = parse_body(SourceCreate, request.get_json(silent=True) or {})
    source = DataSource(
        name=payload.name,
        source_type=payload.source_type,
        url=payload.url,
        country_codes=[c.upper() for c in payload.country_codes],
        categories=payload.categories,
        access_method=payload.access_method,
        license_terms=payload.license_terms,
        reliability_notes=payload.reliability_notes,
    )
    db.session.add(source)
    db.session.commit()
    audit("source.create", "data_source", source.id)
    db.session.commit()
    return ok({"id": source.id, "name": source.name, "url": source.url}, status=201)


@bp.get("/regions")
def list_regions():
    rows = list(db.session.scalars(select(Region).where(Region.country_code == "TN").order_by(Region.name.asc())))
    return ok([{"id": r.id, "code": r.code, "name": r.name, "level": r.level} for r in rows])
