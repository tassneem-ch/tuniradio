from __future__ import annotations

import re
import unicodedata
from collections import Counter

from sqlalchemy import select

from .extensions import db
from .models import (
    Broadcast,
    BroadcastKeyword,
    BroadcastLanguage,
    BroadcastSummary,
    BroadcastTopic,
    Entity,
    EntityAlias,
    EntityMention,
    Topic,
    Transcript,
    TranscriptSegment,
)


ANALYSIS_METHOD = "deterministic-v1"

TOPIC_TAXONOMY = [
    {
        "slug": "politics-public-affairs", "name_en": "Politics and public affairs", "name_ar": "السياسة والشأن العام", "name_fr": "Politique et affaires publiques",
        "keywords": ["politique", "gouvernement", "ministre", "ministry", "parlement", "élection", "election", "président", "president", "سياسة", "الحكومة", "وزير", "البرلمان", "انتخابات", "رئيس", "الشأن العام", "الدولة", "السيادة"],
    },
    {
        "slug": "economy-finance", "name_en": "Economy and finance", "name_ar": "الاقتصاد والمالية", "name_fr": "Économie et finance",
        "keywords": ["économie", "economie", "finance", "inflation", "دينار", "dinar", "budget", "ميزانية", "بنك", "bank", "bourse", "taxe", "impôt", "اقتصاد", "مالية", "التمويل", "الاستثمار", "investissement", "سوق"],
    },
    {
        "slug": "business-entrepreneurship", "name_en": "Business and entrepreneurship", "name_ar": "الأعمال وريادة الأعمال", "name_fr": "Entreprise et entrepreneuriat",
        "keywords": ["startup", "start-up", "entrepreneur", "entreprise", "business", "incubateur", "incubator", "projet", "شركة", "مقاولة", "ريادة", "مشروع", "مؤسسة", "استثمار", "صغار"],
    },
    {
        "slug": "technology-innovation", "name_en": "Technology and innovation", "name_ar": "التكنولوجيا والابتكار", "name_fr": "Technologie et innovation",
        "keywords": ["technologie", "technology", "numérique", "digital", "intelligence artificielle", "artificial intelligence", "innovation", "cyber", "تكنولوجيا", "رقمي", "ذكاء اصطناعي", "ابتكار", "إنترنت", "انترنت", "برمجة", "تطبيق"],
    },
    {
        "slug": "education-research", "name_en": "Education and research", "name_ar": "التعليم والبحث", "name_fr": "Éducation et recherche",
        "keywords": ["université", "universite", "university", "école", "ecole", "school", "recherche", "research", "étudiant", "etudiant", "formation", "جامعة", "مدرسة", "تعليم", "بحث", "طالب", "تكوين", "دراسة"],
    },
    {
        "slug": "health", "name_en": "Health", "name_ar": "الصحة", "name_fr": "Santé",
        "keywords": ["santé", "sante", "health", "hôpital", "hopital", "hospital", "médecin", "medecin", "vaccin", "صحة", "مستشفى", "طبيب", "دواء", "وباء", "تلقيح", "علاج"],
    },
    {
        "slug": "culture-entertainment", "name_en": "Culture and entertainment", "name_ar": "الثقافة والترفيه", "name_fr": "Culture et divertissement",
        "keywords": ["culture", "musique", "music", "cinéma", "cinema", "film", "festival", "théâtre", "theatre", "livre", "ثقافة", "موسيقى", "سينما", "مسرح", "مهرجان", "كتاب", "فن"],
    },
    {
        "slug": "sports", "name_en": "Sports", "name_ar": "الرياضة", "name_fr": "Sport",
        "keywords": ["sport", "football", "match", "équipe", "equipe", "team", "joueur", "championnat", "رياضة", "كرة", "مباراة", "فريق", "لاعب", "بطولة", "هدف"],
    },
    {
        "slug": "environment", "name_en": "Environment", "name_ar": "البيئة", "name_fr": "Environnement",
        "keywords": ["environnement", "environment", "climat", "climate", "eau", "water", "pollution", "énergie", "energie", "بيئة", "مناخ", "مياه", "تلوث", "طاقة", "تغير"],
    },
    {
        "slug": "society-local-news", "name_en": "Society and local news", "name_ar": "المجتمع والأخبار المحلية", "name_fr": "Société et actualité locale",
        "keywords": ["société", "societe", "society", "citoyen", "citizen", "quartier", "région", "region", "مجتمع", "مواطن", "حي", "جهة", "محلي", "ولاية", "بلدية", "خدمات"],
    },
    {
        "slug": "other", "name_en": "Other", "name_ar": "أخرى", "name_fr": "Autre", "keywords": [],
    },
]

STOPWORDS = {
    # Arabic
    "في", "من", "على", "الى", "إلى", "عن", "مع", "هذا", "هذه", "ذلك", "التي", "الذي", "الذين", "كان", "كانت", "يكون", "هو", "هي", "هم", "احنا", "أحنا", "يعني", "حتى", "ولا", "ما", "لا", "أن", "ان", "أنا", "انا", "أنت", "انت", "كل", "بعد", "قبل", "عند", "فيه", "فيها", "منه", "منها", "عليه", "عليها", "اللي", "الي", "هاذا", "هذايا", "متاع", "برشا", "شي", "حاجة", "كي", "كيف", "وين", "فما", "موش", "مش", "باش", "تواني", "تونس", "تونسي", "التونسية",
    # French / English
    "les", "des", "une", "pour", "avec", "dans", "sur", "par", "pas", "plus", "mais", "est", "sont", "être", "etre", "nous", "vous", "ils", "elles", "cette", "ces", "aux", "qui", "que", "quoi", "dont", "comme", "tout", "tous", "toute", "toutes", "leur", "leurs", "aussi", "bien", "fait", "faire", "peut", "sans", "sous", "entre", "vers", "chez", "the", "and", "for", "with", "from", "this", "that", "these", "those", "you", "your", "are", "was", "were", "have", "has", "had", "not", "but", "they", "their", "will", "would", "can", "could", "about", "into", "over", "than", "then", "them", "there", "here", "what", "when", "where", "which", "who", "how", "all", "any", "our", "out", "its", "it's", "is", "to", "of", "in", "on", "at", "by", "as", "an", "or", "be", "we", "he", "she", "his", "her", "i",
}

AR_DIACRITICS = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED\u0640]")
WORD_RE = re.compile(r"[A-Za-z\u0600-\u06FF]{3,}")
ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_CHAR_RE = re.compile(r"[A-Za-z]")


def normalize_arabic(text: str) -> str:
    text = AR_DIACRITICS.sub("", text or "")
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    return text


def normalize_text(text: str) -> str:
    text = normalize_arabic((text or "").lower())
    text = re.sub(r"[^\w\u0600-\u06FF]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _strip_accents(text: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


STOPWORDS_NORMALIZED = {normalize_text(_strip_accents(word)) for word in STOPWORDS}


def topic_hits(normalized_text: str, keyword: str) -> int:
    needle = normalize_text(_strip_accents(keyword))
    if not needle:
        return 0
    # Phrase or token match. Short tokens use token boundaries to avoid false positives.
    if " " in needle or len(needle) >= 5:
        return len(re.findall(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", normalized_text))
    return normalized_text.split().count(needle)


def analyze_broadcast(broadcast: Broadcast, transcript: Transcript, model_run_id: str | None = None) -> dict:
    """Run deterministic topic/keyword/entity/extractive-summary analysis.

    No generative model is involved. Results are marked auto_extracted and carry
    the deterministic method version, so they are never presented as verified facts.
    """
    segments = sorted(
        db.session.scalars(select(TranscriptSegment).where(TranscriptSegment.transcript_id == transcript.id)),
        key=lambda s: s.seq,
    )
    full_text = transcript.full_text or " ".join(s.text for s in segments)
    norm_full = normalize_text(_strip_accents(full_text))
    evidence = {t.slug: [] for t in db.session.scalars(select(Topic).where(Topic.is_active.is_(True)))}
    topics = list(db.session.scalars(select(Topic).where(Topic.is_active.is_(True)).order_by(Topic.name_en.asc())))

    # Replace existing deterministic results for a clean re-run.
    for model in (BroadcastTopic, BroadcastKeyword, BroadcastSummary, BroadcastLanguage, EntityMention):
        for row in db.session.scalars(select(model).where(model.broadcast_id == broadcast.id)):
            if model is EntityMention and row.extraction_method != "gazetteer-v1":
                continue
            db.session.delete(row)
    db.session.flush()

    # Topics
    scored = []
    for topic in topics:
        if topic.slug == "other":
            continue
        score = 0.0
        for kw in topic.keywords or []:
            hits = topic_hits(norm_full, kw)
            if hits:
                score += hits
                for seg in segments:
                    if topic_hits(normalize_text(_strip_accents(seg.text)), kw):
                        if seg.id not in evidence[topic.slug]:
                            evidence[topic.slug].append(seg.id)
        if score > 0:
            scored.append((topic, score))
    scored.sort(key=lambda pair: (-pair[1], pair[0].slug))
    chosen = scored[:4]
    if not chosen:
        other = next((t for t in topics if t.slug == "other"), None)
        if other:
            chosen = [(other, 0.0)]
    for topic, score in chosen:
        db.session.add(
            BroadcastTopic(
                broadcast_id=broadcast.id,
                topic_id=topic.id,
                score=float(score),
                method="keyword-v1",
                model_run_id=model_run_id,
                verification_status="auto_extracted",
                evidence_segment_ids=evidence.get(topic.slug, [])[:10],
            )
        )

    # Keywords
    token_counts = Counter()
    for token in WORD_RE.findall(norm_full):
        if len(token) < 3 or token.isdigit() or token in STOPWORDS_NORMALIZED:
            continue
        token_counts[token] += 1
    # Prefer words appearing at least twice, then fall back to any long tokens.
    ranked = [(tok, n) for tok, n in token_counts.most_common(60) if n >= 2]
    if len(ranked) < 5:
        ranked = token_counts.most_common(12)
    ranked = ranked[:12]
    for token, count in ranked:
        db.session.add(
            BroadcastKeyword(
                broadcast_id=broadcast.id,
                keyword=token,
                normalized_keyword=token,
                score=float(count),
                method="frequency-v1",
                model_run_id=model_run_id,
            )
        )

    # Extractive summaries: all text comes from transcript segments; no new facts are generated.
    def join_segments(items, limit: int) -> str:
        out = []
        size = 0
        for seg in items:
            text = (seg.text or "").strip()
            if not text:
                continue
            if size + len(text) > limit and out:
                break
            out.append(text)
            size += len(text) + 1
        return " ".join(out)[:limit]

    def segment_score(seg: TranscriptSegment) -> float:
        norm = normalize_text(_strip_accents(seg.text))
        return float(sum(1 for kw in token_counts if norm.count(kw) > 0))

    key_segments = sorted(segments, key=lambda s: (-segment_score(s), s.seq))[:5]
    key_segments.sort(key=lambda s: s.seq)
    language = transcript.language_code or "ar"
    summary_rows = [
        ("short", {"text": join_segments(segments[:3], 600)}),
        ("detailed", {"text": join_segments(segments, 1800)}),
        ("key_points", {"points": [{"text": s.text, "start_ms": s.start_ms, "end_ms": s.end_ms} for s in key_segments]}),
    ]
    for summary_type, content in summary_rows:
        if not content.get("text") and not content.get("points"):
            continue
        db.session.add(
            BroadcastSummary(
                broadcast_id=broadcast.id,
                summary_type=summary_type,
                language_code=language,
                content=content,
                method="extractive-v1",
                model_run_id=model_run_id,
                is_ai_generated=False,
                verification_status="auto_extracted",
            )
        )

    # Script-based language mix (not a dialect classifier).
    arabic_chars = len(ARABIC_CHAR_RE.findall(full_text))
    latin_chars = len(LATIN_CHAR_RE.findall(full_text))
    total = arabic_chars + latin_chars
    if total:
        if arabic_chars:
            db.session.add(BroadcastLanguage(broadcast_id=broadcast.id, language_code="ar", share=round(arabic_chars / total, 4), method="script-estimate-v1", model_run_id=model_run_id))
        if latin_chars:
            db.session.add(BroadcastLanguage(broadcast_id=broadcast.id, language_code="und-Latn", share=round(latin_chars / total, 4), method="script-estimate-v1", model_run_id=model_run_id))

    # Gazetteer entity mentions only. Do not guess people or organisations from unknown text.
    aliases = list(
        db.session.execute(
            select(EntityAlias, Entity).join(Entity, EntityAlias.entity_id == Entity.id).where(Entity.merged_into_id.is_(None))
        )
    )
    alias_map = []
    for alias, entity in aliases:
        norm = normalize_text(_strip_accents(alias.alias))
        if norm:
            alias_map.append((norm, alias.alias, entity))
    # canonical names are aliases too
    for entity in db.session.scalars(select(Entity).where(Entity.merged_into_id.is_(None))):
        norm = normalize_text(_strip_accents(entity.canonical_name))
        if norm and all(norm != a[0] for a in alias_map):
            alias_map.append((norm, entity.canonical_name, entity))
    alias_map.sort(key=lambda item: len(item[0]), reverse=True)
    mention_count = 0
    for seg in segments:
        norm_seg = normalize_text(_strip_accents(seg.text))
        used: set[str] = set()
        for needle, surface, entity in alias_map:
            if entity.id in used or not needle or needle not in norm_seg:
                continue
            db.session.add(
                EntityMention(
                    entity_id=entity.id,
                    broadcast_id=broadcast.id,
                    transcript_segment_id=seg.id,
                    surface_text=surface[:240],
                    mention_type="incidental",
                    extraction_method="gazetteer-v1",
                    confidence=0.9,
                    model_run_id=model_run_id,
                    verification_status="auto_extracted",
                )
            )
            used.add(entity.id)
            mention_count += 1
            if mention_count >= 100:
                break
        if mention_count >= 100:
            break

    db.session.flush()
    return {
        "topics": [{"slug": t.slug, "score": s} for t, s in chosen],
        "keywords": [{"keyword": k, "score": c} for k, c in ranked],
        "summaries": [s[0] for s in summary_rows if s[1].get("text") or s[1].get("points")],
        "entities": mention_count,
        "method": ANALYSIS_METHOD,
    }
