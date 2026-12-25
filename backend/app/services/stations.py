from __future__ import annotations

import re
import unicodedata
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import selectinload

from ..errors import ConflictError, NotFoundError, ValidationError
from ..extensions import db
from ..models import DataSource, Region, Station, StationAlias, StationClaim, StationLanguage, StationRegion, utcnow
from ..schemas import ClaimCreate, StationCreate, StationUpdate

LANGUAGE_RE = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return value[:140] or f"station-{uuid.uuid4().hex[:8]}"


def _parse_dt(value: str | None):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValidationError("Invalid ISO-8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def get_source_or_404(source_id: str) -> DataSource:
    source = db.session.get(DataSource, source_id)
    if source is None:
        raise NotFoundError("Data source not found.")
    return source


def _base_query():
    return select(Station).options(
        selectinload(Station.aliases),
        selectinload(Station.claims),
        selectinload(Station.regions).selectinload(StationRegion.region),
        selectinload(Station.languages),
    )


def get_station_by_slug(slug: str) -> Station:
    station = db.session.scalar(_base_query().where(Station.slug == slug))
    if station is None:
        station = db.session.scalar(_base_query().where(Station.id == slug))
    if station is None:
        raise NotFoundError("Station not found.")
    return station


def list_stations(*, q: str | None = None, station_type: str | None = None, region: str | None = None, language: str | None = None, status: str | None = None, limit: int = 50, offset: int = 0) -> tuple[list[Station], int]:
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    query = _base_query()
    count_query = select(func.count(func.distinct(Station.id)))
    filters = []
    if q:
        pattern = f"%{q.strip()}%"
        filters.append(
            or_(
                Station.name.ilike(pattern),
                Station.name_ar.ilike(pattern),
                Station.name_fr.ilike(pattern),
                Station.description.ilike(pattern),
                Station.aliases.any(StationAlias.alias.ilike(pattern)),
            )
        )
    if station_type:
        if station_type not in {"public", "private", "associative", "community", "online", "other"}:
            raise ValidationError("Invalid station_type filter.")
        filters.append(Station.station_type == station_type)
    if status:
        if status not in {"active", "inactive", "unknown"}:
            raise ValidationError("Invalid status filter.")
        filters.append(Station.status == status)
    if region:
        region_row = db.session.scalar(select(Region).where(Region.code == region))
        if region_row is None:
            return [], 0
        filters.append(Station.regions.any(StationRegion.region_id == region_row.id))
    if language:
        if not LANGUAGE_RE.fullmatch(language):
            raise ValidationError("Invalid language filter.")
        filters.append(Station.languages.any(StationLanguage.language_code == language))
    for f in filters:
        query = query.where(f)
        count_query = count_query.where(f)
    total = int(db.session.scalar(count_query) or 0)
    stations = list(db.session.scalars(query.order_by(Station.name.asc()).limit(limit).offset(offset)))
    return stations, total


def create_station(payload: StationCreate, *, actor=None) -> Station:
    slug = slugify(payload.slug or payload.name)
    if db.session.scalar(select(Station).where(Station.slug == slug)):
        if payload.slug:
            raise ConflictError("Station slug already exists.")
        slug = f"{slug}-{uuid.uuid4().hex[:6]}"
    station = Station(
        slug=slug,
        name=payload.name.strip(),
        name_ar=payload.name_ar.strip() if payload.name_ar else None,
        name_fr=payload.name_fr.strip() if payload.name_fr else None,
        station_type=payload.station_type,
        country_code=payload.country_code,
        website_url=payload.website_url,
        description=payload.description.strip() if payload.description else None,
        headquarters=payload.headquarters.strip() if payload.headquarters else None,
        status=payload.status,
        last_verified_at=utcnow() if payload.source_id else None,
    )
    db.session.add(station)
    db.session.flush()
    for alias in {a.strip() for a in payload.aliases if a and a.strip()}:
        db.session.add(StationAlias(station_id=station.id, alias=alias[:200], language_code="und"))
    for idx, code in enumerate(dict.fromkeys(payload.languages)):
        if not LANGUAGE_RE.fullmatch(code):
            raise ValidationError(f"Invalid language code: {code}")
        db.session.add(StationLanguage(station_id=station.id, language_code=code, usage_role="primary" if idx == 0 else "secondary"))
    for code in dict.fromkeys(payload.region_codes):
        region = db.session.scalar(select(Region).where(Region.code == code))
        if region is None:
            raise ValidationError(f"Unknown region code: {code}")
        db.session.add(StationRegion(station_id=station.id, region_id=region.id, coverage_type="served"))
    if payload.source_id:
        source = get_source_or_404(payload.source_id)
        for field_name, value in {
            "name": station.name,
            "station_type": station.station_type,
            "website_url": station.website_url,
            "description": station.description,
            "headquarters": station.headquarters,
        }.items():
            if value not in (None, ""):
                db.session.add(
                    StationClaim(
                        station_id=station.id,
                        field_name=field_name,
                        value=value,
                        source_id=source.id,
                        source_url=source.url,
                        origin="source_reported",
                        verification_status="unverified",
                        checked_at=utcnow(),
                    )
                )
    db.session.commit()
    return get_station_by_slug(slug)


def update_station(station: Station, payload: StationUpdate) -> Station:
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        if value is not None:
            setattr(station, key, value)
    db.session.commit()
    return get_station_by_slug(station.slug)


def add_claim(station: Station, payload: ClaimCreate, *, actor=None) -> StationClaim:
    source = get_source_or_404(payload.source_id)
    value = payload.value
    if payload.field_name in {"name", "station_type", "status", "website_url", "description", "headquarters"}:
        if value is not None and not isinstance(value, str):
            raise ValidationError(f"Field {payload.field_name} must be a string or null.")
    claim = StationClaim(
        station_id=station.id,
        field_name=payload.field_name,
        value=value,
        source_id=source.id,
        source_url=payload.source_url or source.url,
        origin=payload.origin,
        verification_status=payload.verification_status,
        confidence=payload.confidence,
        checked_at=_parse_dt(payload.checked_at) or utcnow(),
    )
    db.session.add(claim)
    # Promote only a verified, explicit value into the canonical station projection.
    if payload.origin == "verified" and payload.verification_status == "verified":
        if payload.field_name in {"name", "station_type", "status", "website_url", "description", "headquarters"} and value is not None:
            setattr(station, payload.field_name, value)
            if payload.field_name == "name":
                station.name = str(value).strip()[:200]
            station.last_verified_at = utcnow()
    db.session.commit()
    return claim


def serialize_claim(claim: StationClaim) -> dict:
    return {
        "id": claim.id,
        "field_name": claim.field_name,
        "value": claim.value,
        "origin": claim.origin,
        "verification_status": claim.verification_status,
        "confidence": claim.confidence,
        "source_id": claim.source_id,
        "source_url": claim.source_url,
        "checked_at": claim.checked_at.isoformat() if claim.checked_at else None,
    }


def serialize_station(station: Station, *, detail: bool = False) -> dict:
    data = {
        "id": station.id,
        "slug": station.slug,
        "name": station.name,
        "name_ar": station.name_ar,
        "name_fr": station.name_fr,
        "station_type": station.station_type,
        "country_code": station.country_code,
        "website_url": station.website_url,
        "description": station.description,
        "headquarters": station.headquarters,
        "status": station.status,
        "last_verified_at": station.last_verified_at.isoformat() if station.last_verified_at else None,
        "aliases": sorted({a.alias for a in station.aliases}),
        "region_codes": sorted({r.region.code for r in station.regions if r.region}),
        "languages": sorted({l.language_code for l in station.languages}),
        "claims_count": len(station.claims),
    }
    if detail:
        data["claims"] = [serialize_claim(c) for c in sorted(station.claims, key=lambda c: c.created_at, reverse=True)]
    return data
