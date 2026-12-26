# Phase 6 - Evidence-Backed Ecosystem and Collaboration

**Date:** 26 December 2026
**Scope:** Phase 6 ecosystem layer — entity profiles, relationship extraction/curation, expert discovery rules, rule-based weighted collaboration matching with evidence and explanations, review workflow, separate confirmed collaboration records, and graph data/API/view.
**Status:** Implemented, tested locally (14 backend tests), deployed live on Render + Neon, and verified against the live API. No paid LLM APIs, fabricated people, audience statistics or paid fallbacks are used.

## 1. What was implemented

### Data model and migration

New Alembic revision `3a7c9e1b5d2f` (revises `2cb6ccca2db0`) adds:

| Table | Purpose | Key constraints |
|---|---|---|
| `broadcast_participants` | Actual participants in a broadcast, separate from incidental mentions | Unique `(broadcast_id, person_id, role)`; check `evidence_segment_id IS NOT NULL OR source_id IS NOT NULL`; FKs cascade on broadcast/person/segment delete |
| `person_expertise` | Evidence-backed expertise for person entities | Check topic or non-empty keyword; check segment or source evidence |
| `entity_relationships` | Curated, evidence-backed edges between two entities | Check distinct source/target; check broadcast, segment or source evidence; method `manual-v1`; no unique constraint (history allowed) |
| `collaboration_recommendations` | Rule-based suggestions only | Check target shape per recommendation type; stores score, JSON score breakdown, rationale, algorithm version, review status/reviewer/note |
| `recommendation_evidence` | Supporting evidence rows for each recommendation | Check at least one of broadcast, transcript segment or entity reference; cascade with recommendation |
| `collaborations` | Confirmed/recorded collaborations, separate from recommendations | Check exactly one partner (station or entity); cascades not used on stations/entities; admin-only writes |

The existing `entities` / `entity_aliases` / `entity_mentions` tables are reused as the single entity supertype (no `people` / `organizations` / `locations` subtype tables yet).

### Service layer (`backend/app/services/collaboration.py`)

- **Methods/versions:** `collaboration-rules-v1` (recommendations), `graph-v1` (graph), `co-mention-v1` (dynamic co-mention hints), `manual-v1` (curated relationships).
- **Rule-based weighted matching:** deterministic, public-broadcast-only suggestions for `station_org`, `station_station`, `expert_station` and `brand_station`. Scores come from fixed weights and components (`mentions`, `broadcasts`, `topics`, `shared_topics` / `station_coverage`, `verified_expertise` / `station_topic_coverage`, etc.), always summing to the stored total. Thresholds: entity mentions ≥ 3, shared topic coverage ≥ 4, expert/station ≥ 6.
- **Evidence and explanations:** every suggestion requires at least one linked evidence row (broadcast/segment/entity); responses include the score breakdown, weights, components, matched topics, evidence rows (`entity_mention`, `shared_topic`, `verified_expertise`, `public_source`, `station_topic_coverage`) and an explicit disclaimer that a suggestion is not a confirmed collaboration. No audience, reach, rating or demographic data exists anywhere in the schema or responses.
- **Review workflow:** `suggested -> reviewed | accepted | dismissed`; `reviewed -> accepted | dismissed | suggested`; `accepted -> reviewed`; `dismissed -> reviewed`. Re-generation refreshes only `suggested` rows and preserves human decisions. Accepting a recommendation updates only its status/note; it never inserts a `collaborations` row.
- **Visibility filtering:** recommendations, evidence, expertise, relationships and graph edges are filtered by broadcast accessibility (`_broadcast_access_filter`). A recommendation with no accessible evidence is hidden from that caller.
- **Expert rules:** expertise is returned/listed only when `verification_status == "verified"` and backed by an interview/guest participant segment or a registered public source. Incidental mentions cannot become participants or experts.
- **Curated relationships:** evidence is mandatory (broadcast, transcript segment or registered source); duplicate identical evidence-backed edges are rejected with 409. Relationship visibility follows the evidence broadcast's accessibility.
- **Authoring/curation:** participants (with segment or source evidence), expertise records, relationships, collaborations (create/patch/validation).

### API routes (`backend/app/api/collaboration.py`)

| Method + path | Access | Notes |
|---|---|---|
| `GET /api/v1/recommendations` | Public/visibility-filtered | Filters: `status`, `type`, `station_id`, `entity_id`, pagination; response meta includes disclaimer |
| `GET /api/v1/recommendations/<id>` | Visibility-filtered | Hidden if evidence is inaccessible (404) |
| `POST /api/v1/recommendations/generate` | Researcher/admin | Recomputes deterministic suggestions; response reports created/updated/removed/skipped reviewed |
| `POST /api/v1/recommendations/<id>/review`, `PATCH /api/v1/recommendations/<id>` | Researcher/admin | Status/note update only; response `workflow_note` states no collaboration is created |
| `GET /api/v1/collaborations`, `GET /api/v1/collaborations/<id>` | Public | Filters: `status`, `station_id`, `type` |
| `POST /api/v1/collaborations`, `PATCH /api/v1/collaborations/<id>` | Admin only | Validates partner shape/type, dates, verified evidence (source or evidence URL) |
| `GET /api/v1/experts` | Visibility-filtered | Filters: `q`, `topic`; meta includes evidence rule |
| `POST /api/v1/broadcasts/<id>/participants` | Researcher/admin | Requires segment or source evidence; participant must be a non-merged person entity |
| `POST /api/v1/entities/<id>/expertise` | Researcher/admin | Requires interview evidence from an actual guest/interviewee/expert participant, or a public source |
| `GET /api/v1/entities/<id>/relationships` | Public/visibility-filtered | Only relationships whose evidence broadcast is accessible |
| `POST /api/v1/entities/<id>/relationships` | Researcher/admin | Requires at least one evidence link; relational validation |
| `GET /api/v1/graph` | Public/visibility-filtered | Typed nodes/edges; `include_dismissed` hides dismissed recommendations by default |

Existing `GET /api/v1/entities/<id>` now returns the entity profile enrichment: `topics`, `co_mentioned_entities` (with `co_mention_method: co-mention-v1`), `expertise`, `expertise_rule`, `relationships`, `collaborations` and `recommendations`.

### Frontend (`frontend/src/`)

- New pages: `RecommendationsPage`, `CollaborationsPage`, `ExpertsPage`, `EntitiesPage`, `EntityPage`, `GraphPage`; navigation and routes wired in `App.tsx`, shared types in `types.ts`, styles in `styles.css`.
- Recommendations page: score breakdown with weights/components, rationale, evidence links, disclaimer, generate button and review actions (reviewed/accepted/dismissed/reset) for researchers/admins; read-only for regular users; explicit note that accepting never creates a collaboration.
- Collaborations page: public read-only list with status filter; admin-only create form and inline status/verification updates; evidence and source display.
- Experts page: verified experts only with evidence badges/links and explicit empty state.
- Entities pages: searchable entity directory; profile shows gazetteer mentions, topics, co-mentions, verified expertise, curated relationships, collaborations and recommendations. Researchers/admins get curation forms for expertise and relationships; the broadcast page gains a participant-recording form so interview evidence can be curated end-to-end.
- Network page: list-based graph view with edge-type filter, method/status labels and node links; no graph library or graph database.

## 2. Verification performed

### Local

| Check | Result |
|---|---|
| `pytest backend/tests -q` | **14 passed** (10 existing + 4 Phase 6 tests) |
| `python -m compileall backend/app backend/migrations/versions` | Passed |
| Alembic `flask --app wsgi db upgrade` on fresh SQLite DB | Passed through `3a7c9e1b5d2f` |
| `flask --app wsgi db check` on migrated SQLite DB | `No new upgrade operations detected.` |
| `npm run build` in `frontend` (tsc + Vite) | Passed; assets written to `backend/app/static/` |

Phase 6 test coverage (`backend/tests/test_phase6.py`):

1. Recommendation generation and review workflow: deterministic scores/breakdown totals, evidence types, disclaimer, no audience-stat terms; role enforcement (regular user 403; researcher allowed); transitions, 409 on same/illegal transitions; accepting creates no collaboration; re-generation preserves human-reviewed states; filter validation.
2. Experts require interview or public-source evidence: incidental mentions excluded; regular user cannot curate; researcher can add participant, interview expertise (rejected before participant), public-source expertise; duplicate checks; keyword-only expertise allowed with evidence; no-evidence default rejected; expert recommendation only from verified expertise; entity profile includes expertise/recommendations/rule labels.
3. Collaborations separate and evidence-backed: regular user/researcher 403 on create; admin validation of partner shape, type/entity type, blank title, self-partner, dates, verified-without-evidence; create/update/public list/detail/filter; no recommendation row created by collaboration or vice versa.
4. Curated relationships, entity profile enrichment, visibility and graph: relationship requires evidence, distinct entities, duplicate 409, role enforcement; researcher can read private-evidence relationships, anonymous cannot; entity profile shows topics, co-mentions, expertise/rule, relationships, collaborations, recommendations; graph includes typed nodes/edges (`topic_coverage`, `entity_mention`, `entity_relationship`, `recommendation`, `collaboration`), methods/statuses and filters private evidence for anonymous callers.

## 3. Live verification (26 December 2026)

- **Deploy:** Render deploy `dep-dcnv6akipgvc73dqen40` (commit `9e7f6f1`) is live; `/healthz` returned 200 `ok` and `/readyz` returned 200 `ready`.
- **Migration and seed (Neon project `cool-sky-56775750`, branch `br-divine-resonance-bh6y2etp`):** `alembic_version = 3a7c9e1b5d2f`; seed remains 11 topics, 3 gazetteer organizations, 0 person entities. All five new tables exist and were empty before verification.
- **Public/read endpoints (anonymous):** `GET /api/v1/recommendations` returned 200 with `[]` and a disclaimer; `GET /api/v1/experts` returned 200 with `[]` and `evidence_rule`; `GET /api/v1/collaborations` returned 200 with `[]`; `GET /api/v1/graph` returned `graph-v1` with 2 nodes and 1 `topic_coverage` edge derived from live public broadcasts; HAICA entity profile returned `co_mention_method: co-mention-v1`, empty expertise/relationships/collaborations/recommendations and the expertise rule. No audience-statistics fields were returned.
- **Role enforcement:** anonymous `POST /api/v1/recommendations/generate` and `POST /api/v1/collaborations` returned 401.
- **Admin checks:** admin login succeeded; `POST /api/v1/recommendations/generate` returned 200 with `algorithm_version: collaboration-rules-v1`, `scope: public_broadcasts_only`, `generated: 0` and a disclaimer. The zero count is the honest deterministic result for current live evidence: all 3 live public broadcasts belong to the same station (`radio-nationale`), only 1 topic link exists, there are 0 live gazetteer entity mentions, 0 curated people/experts and 0 collaborations/relationships, so no live threshold (mentions ≥ 3, shared coverage ≥ 4, expert/station ≥ 6) is met. Nothing was fabricated to force a suggestion. Admin `POST /api/v1/collaborations` and `POST /api/v1/entities/<id>/relationships` with empty/invalid payloads returned 422 `validation_error`, confirming routes and validation are wired without creating records.
- **SPA:** served index and JS bundle contained the new Phase 6 screens (`Collaboration recommendations`, `Confirmed collaborations`, `Experts directory`, `Entity profiles`, `Relationship graph data`).
- Review transitions, evidence-backed recommendations/experts and collaboration creation were verified end-to-end in the local test suite with controlled transcripts and curated entities; live data is currently below recommendation thresholds and remains honestly empty.

## 4. Known limitations

1. Minimal Phase 6 slice: single `Entity` supertype; no `people`/`organizations`/`locations` subtype tables.
2. Relationship "extraction" is dynamic deterministic co-mention hints plus curated, evidence-backed `entity_relationships`; there is no open-domain NER or automatic relationship extraction model, so unverified inferred edges are not written automatically.
3. Recommendations are deterministic additive rules over public broadcast evidence, not machine learning; expert/station and brand/station suggestions depend on curated verified expertise and gazetteer brand entities actually present in accessible public broadcast transcripts.
4. The graph is served as list data and a list/table UI, not a force-directed canvas or graph database.
5. No people, experts or collaborations are seeded; honest empty states remain until real evidence is curated.
6. Review UI covers status and note; it does not yet show a full audit-history timeline beyond `reviewed_by`/`reviewed_at` and `review_note`.
7. Multi-researcher collaboration editing concurrency relies on normal request-level database transactions; no optimistic locking/version column.
