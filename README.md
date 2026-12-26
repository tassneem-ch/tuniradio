# TuniRadio

TuniRadio is a Tunisian radio intelligence and collaboration platform. The repository currently contains the Phase 1-6 foundation:

- Flask backend with application factory, blueprints, auth, RBAC, API tokens, CSRF protection and structured errors.
- PostgreSQL/SQLAlchemy schema and Alembic migrations; SQLite is the local-development fallback.
- Curated radio registry with per-field source claims and verification status.
- Audio upload tickets, local/S3-compatible storage adapters, browser recorder, durable processing jobs and quotas.
- Worker pipeline with ASR adapter interface (`fake` for tests, `faster_whisper` for real CPU transcription on Modal).
- Phase 5 deterministic broadcast intelligence: taxonomy topics, keywords, extractive summaries, script-based language distribution and gazetteer entity mentions, all labeled `auto_extracted` with method versions. No paid LLM API is used.
- Phase 6 evidence-backed ecosystem: entity profiles with topics, gazetteer mentions, deterministic co-mention hints and curated relationships; verified experts only from interview participation or registered public sources; rule-based collaboration recommendations with score breakdowns, evidence and review workflow kept separate from admin-created collaboration records; list-based graph API and UI. No audience statistics, invented people or paid LLM APIs are used.
- React + TypeScript dashboard: login, dashboard analytics, station directory, upload/recorder, jobs, archive with transcript/topic/entity filters, broadcast analysis and transcript viewer, recommendation review, collaboration records, experts, entity profiles, participant/expertise/relationship curation and network view.
- Dockerfile (multi-stage React build + Flask/Gunicorn) and Render blueprint for deployment.

The Phase 0 research and architecture report is in [`docs/phase-0-report.md`](docs/phase-0-report.md). Implementation status is in [`docs/phase-1-4-progress.md`](docs/phase-1-4-progress.md), [`docs/phase-5-progress.md`](docs/phase-5-progress.md) and [`docs/phase-6-progress.md`](docs/phase-6-progress.md); live deployment details are in [`docs/live-deployment.md`](docs/live-deployment.md).

## Quick start (local development)

Prerequisites: Python 3.11+, Node.js 20+.

```powershell
# From the repository root
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt

cd backend
$env:PYTHONPATH = "."
..\.venv\Scripts\python.exe -m flask --app wsgi db upgrade
..\.venv\Scripts\python.exe -m flask --app wsgi seed
..\.venv\Scripts\python.exe -m flask --app wsgi create-user --email admin@example.test --role admin
```

Start the API:

```powershell
# backend directory; ASR_PROVIDER=fake is only for local pipeline testing
$env:ASR_PROVIDER = "fake"
..\.venv\Scripts\python.exe -m flask --app wsgi run --host 127.0.0.1 --port 5000
```

Build the frontend once (Flask serves `backend/app/static`):

```powershell
cd frontend
npm install
npm run build
```

Or use the Vite dev server with its API proxy:

```powershell
cd frontend
npm run dev
```

Process one queued job in another terminal:

```powershell
cd backend
$env:PYTHONPATH = "."
$env:ASR_PROVIDER = "fake"   # tests only; never produces a real transcript
..\.venv\Scripts\python.exe -m flask --app wsgi worker-once
```

For real transcription, install `backend/requirements-worker.txt`, set `ASR_PROVIDER=faster_whisper` and optionally `ASR_MODEL` to a local CTranslate2 model directory or a Hugging Face CTranslate2 repository. The worker environment must provide FFmpeg for non-WAV or non-16 kHz mono input. Remote production uses the Modal app in `backend/modal_worker.py`.

Open `http://127.0.0.1:5000` and sign in with the account created by `create-user`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
cd frontend
npm run typecheck
npm run build
```

Current result: **14 backend tests pass**; frontend typecheck and production build pass. The tests cover auth/CSRF, API tokens, station RBAC and claims, upload validation, idempotency, daily quota, cross-user access, cancel/retry, the full fake-ASR job -> transcript -> public broadcast flow, Phase 5 deterministic analysis (topics, keywords, summaries, language mix, entities, archive filters, re-analysis and overview counts), and Phase 6 ecosystem features (rule-based recommendation scoring/evidence/disclaimers, review transitions and role enforcement, separation from collaborations, expert evidence rules, admin-only collaboration writes, curated relationships, private evidence visibility filtering and graph data).

## Configuration

Copy `.env.example` to `.env` and adjust. Key settings:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL URL in production; SQLite default for local development |
| `STORAGE_BACKEND` | `local` for development, `s3` for Neon Object Storage / R2 / S3-compatible storage |
| `S3_ENDPOINT_URL`, `S3_BUCKET`/`STORAGE_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Object-storage credentials; never commit them |
| `MAX_AUDIO_BYTES`, `MAX_STORAGE_BYTES`, `MAX_AUDIO_DURATION_SECONDS` | Hard upload limits |
| `DAILY_JOB_LIMIT`, `DAILY_USER_JOB_LIMIT` | Workspace and per-user daily processing limits |
| `RETENTION_DAYS` | Original-audio retention target |
| `ASR_PROVIDER` | `unavailable`, `fake` (tests only), or `faster_whisper` |
| `ASR_MODEL` | Model repository or local CTranslate2 model directory |
| `SESSION_COOKIE_SECURE` | Set to `1` behind HTTPS in production |
| `MODAL_TRIGGER_URL`, `MODAL_TRIGGER_SECRET` (fallback `TRIGGER_SHARED_SECRET`), `MODAL_TRIGGER_TIMEOUT_SECONDS` | Best-effort Flask -> Modal worker trigger; defaults to 15 seconds for cold starts |

## Remote deployment

The live free-tier topology is:

- **Render Free Web Service** - Flask API + built React SPA at https://tuniradio.onrender.com (Frankfurt, Docker).
- **Neon Free PostgreSQL** - production database and migrations/startup seed.
- **Neon Object Storage** - `tuniradio-audio` bucket with browser upload CORS configured.
- **Modal CPU worker** - `tuniradio-worker` with `faster-whisper` (Whisper-small TN CT2), model-cache volume, authenticated trigger and hourly recovery sweep.

The live acceptance path (upload -> storage -> job -> automatic Modal transcription -> transcript -> deterministic Phase 5 analysis -> public retrieval) passed. See [`docs/live-deployment.md`](docs/live-deployment.md) for resources, IDs, trigger/CORS fixes and limitations.

## Phase 6 ecosystem routes

| Method + path | Access | Purpose |
|---|---|---|
| `GET /api/v1/recommendations`, `GET /api/v1/recommendations/<id>` | Visibility-filtered read | Rule-based suggestions with score breakdown, evidence and disclaimer |
| `POST /api/v1/recommendations/generate` | Researcher/admin | Deterministically refresh suggestions; human-reviewed decisions are preserved |
| `PATCH /api/v1/recommendations/<id>` (alias `POST .../review`) | Researcher/admin | Update review status and note only; never creates a collaboration |
| `GET /api/v1/collaborations`, `GET /api/v1/collaborations/<id>` | Public read | Recorded confirmed collaborations |
| `POST /api/v1/collaborations`, `PATCH /api/v1/collaborations/<id>` | Admin only | Create/update curated records; verified records require source or evidence URL |
| `GET /api/v1/experts` | Visibility-filtered read | People with verified, evidence-backed expertise only |
| `POST /api/v1/broadcasts/<id>/participants` | Researcher/admin | Record an actual participant with segment or source evidence |
| `POST /api/v1/entities/<id>/expertise` | Researcher/admin | Record expertise backed by an interview segment or registered source |
| `GET/POST /api/v1/entities/<id>/relationships` | Public read; researcher/admin write | Evidence-backed curated entity relationships |
| `GET /api/v1/graph` | Visibility-filtered read | Nodes and typed edges from accessible records (no audience statistics) |

## Key limitations at this stage

- Phase 5 analysis is deterministic and conservative: taxonomy keyword topics/keywords, script-share language mix, gazetteer-only entities (3 seeded organizations) and extractive summaries. It is labeled `auto_extracted`, not verified fact, and does not use paid LLM APIs.
- Entity extraction covers only seeded gazetteer aliases; no open-domain NER model is used. The 15-second live sample does not mention seeded entities, so live entity mention counts are currently zero (verified in unit tests).
- Phase 6 is a minimal slice of the Phase 0 report: it reuses the single `Entity` supertype instead of the proposed `people`/`organizations`/`locations` subtype tables, uses deterministic co-mention hints (`co-mention-v1`) in addition to curated evidence-backed relationships, and provides a list-based graph view rather than a graph database or canvas visualisation. No people or experts are seeded; the experts directory stays empty until real evidence is curated.
- Recommendations are deterministic rules over public broadcast evidence (mentions, shared topics, verified expertise), not machine learning and not audience measurement. No audience, reach or rating statistics are collected or displayed.
- Archive search uses SQL `ILIKE` over title, description, transcript text and segments; ranked PostgreSQL full-text search is not implemented yet.
- The default development `ASR_PROVIDER=unavailable` refuses to invent a transcript. Use `fake` only for pipeline tests.
- ASR quality is unproven on diverse real Tunisian radio; only a 15-second model-card sample has been tested live.
- TuniSpeech large-v2 is research/non-commercial (CC-BY-NC-4.0); do not use it as the production model without a licence decision.
- Retention cleanup, password change/rotation, per-IP rate limiting and browser automation E2E remain future work.
- LinTO was removed from the Daytona sandbox at the owner's request; the prior `/root/voice` Tandim ASR service is not usable as before.
