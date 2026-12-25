from __future__ import annotations

from sqlalchemy import func, select

from .analysis import TOPIC_TAXONOMY
from .extensions import db
from .models import DataSource, Entity, EntityAlias, Region, Station, StationAlias, StationClaim, StationLanguage, StationRegion, Topic, utcnow
from .services.stations import slugify


GOVERNORATES = [
    ("TN-11", "Tunis"), ("TN-12", "Ariana"), ("TN-13", "Ben Arous"), ("TN-14", "La Manouba"),
    ("TN-21", "Nabeul"), ("TN-22", "Zaghouan"), ("TN-23", "Bizerte"),
    ("TN-31", "Béja"), ("TN-32", "Jendouba"), ("TN-33", "Le Kef"), ("TN-34", "Siliana"),
    ("TN-41", "Kairouan"), ("TN-42", "Kasserine"), ("TN-43", "Sidi Bouzid"),
    ("TN-51", "Sousse"), ("TN-52", "Monastir"), ("TN-53", "Mahdia"),
    ("TN-61", "Sfax"), ("TN-62", "Gafsa"), ("TN-63", "Tozeur"),
    ("TN-71", "Kébili"), ("TN-72", "Gabès"), ("TN-73", "Médenine"), ("TN-81", "Tataouine"),
]

SOURCES = [
    ("HAICA — Radios publiques", "regulator", "https://haica.tn/fr/radios/radios-publiques",
     ["Public radio licensing/establishment, coverage and contact data where published."]),
    ("HAICA — Radios privées", "regulator", "https://haica.tn/fr/radios/radios-privees",
     ["Private radio licensing category and published station metadata."]),
    ("HAICA — Radios associatives", "regulator", "https://haica.tn/fr/radios/radios-associatives",
     ["Associative/community radio licensing category and published station metadata."]),
    ("Office National de la Télédiffusion — Radios", "broadcaster", "https://www.telediffusion.net.tn/radios_fm.html",
     ["Public/private/associative radio lists and FM coverage."]),
    ("Établissement de la Radio Tunisienne", "broadcaster", "https://radiotunisienne.tn/",
     ["Official public broadcaster station list and public station websites."]),
]

# (name, name_ar, slug, type, region, languages, website, source key, status)
PUBLIC = [
    ("Radio Nationale", "الإذاعة الوطنية", "radio-nationale", "public", "TN-11", ["ar", "fr"], "https://radionationale.tn/", "haica_public"),
    ("Radio Jeunes", "إذاعة الشباب", "radio-jeunes", "public", "TN-11", ["ar", "fr"], "https://radiojeunes.tn/", "haica_public"),
    ("RTCI — Radio Tunis Chaîne Internationale", "إذاعة تونس الدولية", "rtci", "public", "TN-11", ["ar", "fr", "en"], "https://rtci.tn/", "haica_public"),
    ("Radio Tunisie Culture", "إذاعة تونس الثقافية", "radio-tunisie-culture", "public", "TN-11", ["ar", "fr"], "https://radioculturelle.tn/", "haica_public"),
    ("Radio Zitouna", "إذاعة الزيتونة", "radio-zitouna", "public", "TN-11", ["ar"], "https://radiozaitouna.tn/", "ert"),
    ("Radio Panorama", "إذاعة بانوراما", "radio-panorama", "public", "TN-11", ["ar"], None, "haica_public"),
    ("Radio Sfax", "إذاعة صفاقس", "radio-sfax", "public", "TN-61", ["ar"], "https://radiosfax.tn/", "haica_public"),
    ("Radio Monastir", "إذاعة المنستير", "radio-monastir", "public", "TN-52", ["ar"], "https://radiomonastir.tn/", "haica_public"),
    ("Radio Le Kef", "إذاعة الكاف", "radio-le-kef", "public", "TN-33", ["ar"], "https://radiokef.tn/", "haica_public"),
    ("Radio Gafsa", "إذاعة قفصة", "radio-gafsa", "public", "TN-62", ["ar"], "https://radiogafsa.tn/", "haica_public"),
    ("Radio Tataouine", "إذاعة تطاوين", "radio-tataouine", "public", "TN-81", ["ar"], "https://radiotataouine.tn/", "haica_public"),
    ("Radio Kasserine", "إذاعة القصرين", "radio-kasserine", "public", "TN-42", ["ar"], "https://radiokasserine.tn/", "ert"),
]

PRIVATE = [
    ("Mosaïque FM", "موزاييك إف إم", "mosaique-fm", "private", "TN-11", ["ar", "fr"], None, "haica_private"),
    ("Jawhara FM", "جوهرة إف إم", "jawhara-fm", "private", "TN-51", ["ar"], None, "haica_private"),
    ("Express FM", "إكسبريس إف إم", "express-fm", "private", "TN-11", ["ar", "fr"], None, "haica_private"),
    ("Shems FM", "شمس إف إم", "shems-fm", "private", "TN-11", ["ar"], None, "haica_private"),
    ("Diwan FM", "ديوان إف إم", "diwan-fm", "private", "TN-51", ["ar"], None, "ont"),
    ("Sabra FM", "صبرة إف إم", "sabra-fm", "private", "TN-41", ["ar"], None, "haica_private"),
    ("Cap FM", "كاب إف إم", "cap-fm", "private", "TN-21", ["ar"], None, "ont"),
    ("IFM", "آي إف إم", "ifm", "private", "TN-51", ["ar"], None, "haica_private"),
]

ASSOCIATIVE = [
    ("Radio Nefzawa FM", "إذاعة نفزاوة", "nefzawa-fm", "associative", "TN-71", ["ar"], None, "haica_associative"),
    ("Radio Dream FM", "إذاعة دريم", "dream-fm", "associative", "TN-41", ["ar"], None, "haica_associative"),
    ("Mines FM", "إذاعة المناجم", "mines-fm", "associative", "TN-62", ["ar"], None, "haica_associative"),
    ("Radio Djerid FM", "إذاعة الجريد", "radio-djerid-fm", "associative", "TN-63", ["ar"], None, "haica_associative"),
]


def _ensure_sources() -> dict[str, DataSource]:
    key_map = {
        "HAICA — Radios publiques": "haica_public",
        "HAICA — Radios privées": "haica_private",
        "HAICA — Radios associatives": "haica_associative",
        "Office National de la Télédiffusion — Radios": "ont",
        "Établissement de la Radio Tunisienne": "ert",
    }
    result = {}
    for name, source_type, url, categories in SOURCES:
        source = db.session.scalar(select(DataSource).where(DataSource.name == name))
        if source is None:
            source = DataSource(
                name=name,
                source_type=source_type,
                url=url,
                country_codes=["TN"],
                categories=categories,
                access_method="public_web",
                reliability_notes="Official public source. Re-check before publishing updates; counts and station status can change.",
                last_checked_at=utcnow(),
                is_active=True,
            )
            db.session.add(source)
            db.session.flush()
        result[key_map[name]] = source
    return result


def _ensure_regions() -> dict[str, Region]:
    country = db.session.scalar(select(Region).where(Region.code == "TN"))
    if country is None:
        country = Region(country_code="TN", code="TN", name="Tunisia", level="country")
        db.session.add(country)
        db.session.flush()
    result = {}
    for code, name in GOVERNORATES:
        region = db.session.scalar(select(Region).where(Region.country_code == "TN", Region.code == code))
        if region is None:
            region = Region(country_code="TN", code=code, name=name, level="governorate", parent_id=country.id)
            db.session.add(region)
            db.session.flush()
        result[code] = region
    return result


def _add_station(row, source: DataSource, regions: dict[str, Region]):
    name, name_ar, slug, station_type, region_code, languages, website, source_key = row
    now = utcnow()
    station = Station(
        slug=slug or slugify(name),
        name=name,
        name_ar=name_ar,
        station_type=station_type,
        country_code="TN",
        website_url=website,
        status="active" if station_type == "public" else "unknown",
        last_verified_at=now,
    )
    db.session.add(station)
    db.session.flush()
    db.session.add(StationAlias(station_id=station.id, alias=name, language_code="en", alias_type="official"))
    if region_code in regions:
        db.session.add(StationRegion(station_id=station.id, region_id=regions[region_code].id, coverage_type="served", source_id=source.id, status="verified"))
    for idx, lang in enumerate(languages):
        db.session.add(StationLanguage(station_id=station.id, language_code=lang, usage_role="primary" if idx == 0 else "secondary", source_id=source.id))
    for field_name, value in [("name", name), ("station_type", station_type)]:
        db.session.add(StationClaim(station_id=station.id, field_name=field_name, value=value, source_id=source.id, source_url=source.url, origin="verified", verification_status="verified", checked_at=now))
    if website:
        db.session.add(StationClaim(station_id=station.id, field_name="website_url", value=website, source_id=source.id, source_url=source.url, origin="verified", verification_status="verified", checked_at=now))


def _ensure_topics() -> int:
    for row in TOPIC_TAXONOMY:
        topic = db.session.scalar(select(Topic).where(Topic.slug == row["slug"]))
        if topic is None:
            topic = Topic(
                slug=row["slug"],
                name_en=row["name_en"],
                name_ar=row.get("name_ar"),
                name_fr=row.get("name_fr"),
                keywords=row.get("keywords", []),
                taxonomy_version="1",
                is_active=True,
            )
            db.session.add(topic)
    db.session.flush()
    return len(TOPIC_TAXONOMY)


def _ensure_entities(sources: dict[str, DataSource]) -> int:
    # A tiny, source-backed gazetteer. It is intentionally conservative: no
    # people are invented, and transcripts can only link to entities listed here.
    rows = [
        ("HAICA", "organization", "https://haica.tn/", [
            ("HAICA", "und"), ("Haute Autorité Indépendante de la Communication Audiovisuelle", "fr"),
            ("الهيئة العليا المستقلة للاتصال السمعي والبصري", "ar"),
        ], "haica_public"),
        ("Office National de la Télédiffusion", "organization", "https://www.telediffusion.net.tn/", [
            ("ONT", "und"), ("Office National de la Télédiffusion", "fr"),
        ], "ont"),
        ("Radio Tunisienne", "organization", "https://radiotunisienne.tn/", [
            ("Radio Tunisienne", "fr"), ("Établissement de la Radio Tunisienne", "fr"),
            ("ERT", "und"), ("الإذاعة التونسية", "ar"),
        ], "ert"),
    ]
    for name, etype, website, aliases, source_key in rows:
        entity = db.session.scalar(select(Entity).where(Entity.canonical_name == name))
        if entity is None:
            entity = Entity(
                canonical_name=name,
                entity_type=etype,
                country_code="TN",
                website_url=website,
                verification_status="verified",
            )
            db.session.add(entity)
            db.session.flush()
        for alias, lang in aliases:
            exists = db.session.scalar(select(EntityAlias).where(EntityAlias.entity_id == entity.id, EntityAlias.alias == alias, EntityAlias.language_code == lang))
            if exists is None:
                db.session.add(EntityAlias(entity_id=entity.id, alias=alias, language_code=lang, source_id=sources[source_key].id if source_key in sources else None))
    db.session.flush()
    return len(rows)


def seed_all() -> dict:
    sources = _ensure_sources()
    regions = _ensure_regions()
    topics = _ensure_topics()
    entities = _ensure_entities(sources)
    existing = int(db.session.scalar(select(func.count(Station.id))) or 0)
    if existing:
        db.session.commit()
        return {"created": False, "stations": existing, "sources": len(sources), "regions": len(regions), "topics": topics, "entities": entities}
    for row in PUBLIC:
        _add_station(row, sources[row[7]], regions)
    for row in PRIVATE:
        _add_station(row, sources[row[7]], regions)
    for row in ASSOCIATIVE:
        _add_station(row, sources[row[7]], regions)
    db.session.commit()
    total = int(db.session.scalar(select(func.count(Station.id))) or 0)
    return {"created": True, "stations": total, "sources": len(sources), "regions": len(regions), "topics": topics, "entities": entities}
