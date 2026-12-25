# Phase 1–4 Implementation Status

**Date:** 25 December 2026
**Scope:** Phase 1 (foundation), Phase 2 (station registry), Phase 3 (audio upload and remote-ready processing), Phase 4 (ASR adapter and worker pipeline).
**Status:** Implemented, tested locally, **deployed live** on Render + Neon + Modal, and real-model remote acceptance passed. Remaining gaps are an immediate Flask→Modal trigger, browser E2E automation, retention cleanup and production model benchmarking. See [`live-deployment.md`](live-deployment.md).

## 1. What was implemented

### Phase 1 — Foundation

- Flask application factory (`backend/app/__init__.py`) with configuration, extension initialisation, blueprint registration, central error handling and security headers.
- Blueprints: `auth`, `stations`, `audio`, `jobs`, `broadcasts`, `analytics`, `health`.
- Auth: session login/logout/me, Argon2id password hashing, CSRF double-submit protection, personal API tokens (SHA-256 hashed at rest), role checks (`admin`, `researcher`, `user`).
- Unified API response envelope and error codes.
- Health endpoints `/healthz`, `/readyz`.
- SQLAlchemy 2 models and Alembic migration (`backend/migrations/versions/871ba7df47bf_initial_phase_1_4_schema.py`).
- Structured request/job IDs; transcript content and secrets are not logged.
- React + TypeScript + Vite SPA with login, dashboard, station directory, audio submission/recorder, jobs, archive, transcript viewer.
- Dockerfile (multi-stage Node build + Python runtime), `render.yaml` blueprint, `.env.example`, README.
- CLI: `flask seed`, `flask create-user`, `flask worker-once`.

### Phase 2 — Radio station registry

- Tables: `data_sources`, `regions`, `stations`, `station_aliases`, `station_field_claims`, `station_regions`, `station_languages`.
- Canonical station projection plus append-only source claims with origin (`verified`, `source_reported`, `inferred`, `unavailable`) and verification status.
- Registry API: list/search/filter, profile with claims, researcher/admin create/update, claim addition, data-source list/create, region list.
- Seed dataset: 24 stations (12 public, 8 private, 4 associative), 5 official sources, 24 Tunisian governorates.
- Initial seed uses HAICA / ONT / Radio Tunisienne pages and records source URLs; private/associative entries intentionally leave websites/descriptions empty rather than inventing data. Status is `unknown` for non-public entries where current activity was not independently verified.

### Phase 3 — Audio intake and durable jobs

- Presigned-style upload tickets: local signed upload URL (development) or S3 presigned PUT (Neon Object Storage / R2).
- Browser recorder: MediaRecorder start/pause/resume/stop, elapsed timer, preview, file validation, rights attestation.
- Audio validation: allowlist MIME types, size/duration limits, WAV header probe, byte-count check, SHA-256, retention date.
- Tables: `audio_files`, `broadcasts`, `processing_jobs`, `job_events`.
- Job lifecycle: queued → processing → transcribing → analyzing → completed/failed/cancelled; retries with backoff, leases, cancellation flag, idempotency key, daily workspace/user quotas, storage quota guard.
- Worker claim uses `FOR UPDATE SKIP LOCKED` where supported (PostgreSQL); SQLite ignores row locks, which is fine for single-worker local tests.
- Dashboard and jobs UI poll API and show empty/error/quota states without fabricated values.

### Phase 4 — ASR pipeline foundation

- ASR adapter interface (`backend/app/asr.py`):
  - `UnavailableAdapter` (default; fails safely and keeps the job queued).
  - `FakeAdapter` (tests only; produces explicitly fake text).
  - `FasterWhisperAdapter` for CTranslate2 models (`ASR_PROVIDER=faster_whisper`).
- Worker pipeline: download original once, validate, normalise to 16 kHz mono WAV via FFmpeg when needed, transcribe, store primary transcript + timestamped segments + model run metadata.
- Tables: `model_runs`, `transcripts`, `transcript_segments`.
- Transcript viewer with timestamps, click-to-seek audio, and clear automatic-transcript disclaimer.
- Actual CPU model tests on the Daytona sandbox:
  - LinTO removed (267 MB) with owner permission.
  - Whisper-small TN CT2 (239 MB, Apache-2.0): 15 s sample in 1.85 s (RTF 0.123), similar accuracy to LinTO on that sample, no clear win.
  - TuniSpeech large-v2 CT2 int8 (1.5 GB, CC-BY-NC-4.0): 15 s sample in 7.53 s (RTF 0.502, 2.3 GB RSS); not a clear win on the sample and not production-licensed.
  - Conclusions: the sandbox can host CPU testing, but a higher-accuracy production model (Jais-ASR) needs a GPU; real Tunisian radio clips are required for a meaningful benchmark.

## 2. Tests performed and results

| Check | Result |
|---|---|
| `pytest backend/tests -q` | **9 passed** |
| Python `compileall` | Passed |
| Alembic upgrade on local SQLite database | Passed |
| Seed dataset | 24 stations, 5 sources, 24 regions |
| Frontend `tsc --noEmit` | Passed |
| Frontend `vite build` | Passed (196.9 KB JS, 12.3 KB CSS before gzip) |
| Local API smoke: health, SPA, assets, login, me, overview, station detail | Passed |
| Local cross-process E2E: upload WAV → job → worker (`fake`) → completed transcript → public broadcast | Passed |
| Daytona sandbox start/exec/stop and model CPU tests | Passed; sandbox left stopped |
| Render/Neon/Modal live deployment | **Live** — https://tuniradio.onrender.com; Neon Postgres/Object Storage; Modal worker |
| Real-model remote E2E (Whisper-small TN on Modal, transcript via Render) | **Passed** — job `44aeb8f7-3632-46c3-a4e4-8306219da616` |

Backend test coverage currently includes: auth + CSRF, API token auth, station seed/search/RBAC/claims, upload validation, job create/idempotency/quota, cross-user access, cancel/retry, fake-ASR E2E, empty-state analytics.

## 3. Architectural decisions and deviations

- **Local development defaults:** SQLite + local filesystem storage. Production is configured for PostgreSQL (Neon) + S3-compatible storage (Neon Object Storage or approved R2) via environment variables. No code change is required to switch.
- **No fake data in default runtime:** `ASR_PROVIDER` defaults to `unavailable`. Fake ASR exists only in tests; if unavailable, the job is kept queued with `blocked_reason=asr_unavailable`, not marked completed.
- **Remote worker not yet wired:** `flask worker-once` is a one-shot entry point. It can run in a remote container/sandbox, but the Modal/Daytona trigger/scheduler and shared-secret invocation are not implemented in this pass. This is the largest remaining Phase 3/4 gap.
- **Search:** archive search currently uses SQL `ILIKE` over title/description/transcript/segments. PostgreSQL `tsvector`/`pg_trgm` indexes and ranking are deferred to Phase 5 as planned.
- **No Phase 5/6 placeholders:** topics, keywords, entities, summaries, recommendations and collaborations are not displayed as if implemented; the dashboard explicitly shows an empty Phase 5/6 note.
- **Seed data caution:** only name/type/website claims from official source pages are marked verified; empty fields remain empty. Station status for private/associative entries is not assumed.
- **LinTO removal:** the 267 MB LinTO model in `/opt/models/asr` was deleted on the Daytona sandbox. `/root/voice` code and the local 1.1 GB LLM remain, but the old Tandim ASR path no longer has its Vosk model.

## 4. Known issues / limitations

1. **Immediate remote worker trigger not wired** — uploads create queued jobs; Modal `process_one` must currently be invoked manually (`python -m modal run backend/modal_worker.py::process_one`). The deployed Modal `sweep` runs hourly as a recovery path. A Flask→Modal authenticated trigger is the next improvement.
2. **S3 adapter now tested live** — presigned PUT went directly to Neon Object Storage, the Modal worker downloaded it, and the application issued a working range-download URL.
3. **Source fix for PyAV** — `faster-whisper 1.2.1` needs `av<19`; the worker image pins `av>=11,<19` after the first run exposed the upstream `metadata_errors` mismatch.
4. **SQLite vs PostgreSQL semantics** — local tests use SQLite; row locking, timezone handling and full-text features differ on PostgreSQL. Run the test suite against PostgreSQL before production.
5. **No browser automation E2E** — frontend typecheck/build and API smoke passed; microphone recording needs a manual browser check.
6. **ASR quality unproven on real radio** — only a 15-second model-card sample was tested. Real failing radio clips and a labelled benchmark are needed.
7. **TuniSpeech licence** — CC-BY-NC-4.0; testing only unless the project's use qualifies and is reviewed.
8. **Retention cleanup** — `retention_until` is stored, but no scheduled deletion job is implemented yet.
9. **No rate limiter beyond quotas/CSRF** — per-IP rate limiting remains to be added.

## 5. Remaining tasks before Phase 3/4 can be called production-complete

1. Provision Neon Free project; set `DATABASE_URL`; run `flask db upgrade` and `flask seed`; create admin.
2. Provision Neon Object Storage bucket + S3 credentials (or explicitly approve R2); set `STORAGE_BACKEND=s3`; test upload/complete/download/worker download.
3. Deploy backend on Render Free using Dockerfile/render.yaml; verify HTTPS cookie/CSRF and SPA assets.
4. Deploy worker on Modal Starter (L4/T4) or an approved Daytona worker process; add authenticated trigger + hourly sweeper; run the full E2E acceptance test with real ASR.
5. Run the Phase 4 benchmark on licensed real Tunisian radio clips; select the production model.
6. Add retention cleanup and PostgreSQL-specific search indexes in Phase 5.
