# TuniRadio

TuniRadio is a Tunisian radio intelligence and collaboration platform. This repository currently contains the Phase 1–4 foundation:

- Flask backend with application factory, blueprints, auth, RBAC, API tokens and structured errors.
- PostgreSQL/SQLAlchemy schema and Alembic migration; SQLite is the local-development fallback.
- Curated radio registry with per-field source claims and verification status.
- Audio upload tickets, local/S3-compatible storage adapters, durable processing jobs and quotas.
- Worker pipeline with ASR adapter interface (`fake` for tests, `faster_whisper` for real CPU/GPU transcription).
- React + TypeScript dashboard: login, dashboard, station directory, upload/browser recorder, jobs, archive and transcript viewer.
- Dockerfile and Render blueprint for deployment.

The Phase 0 research and architecture report is in [`docs/phase-0-report.md`](docs/phase-0-report.md). The implementation status and known gaps are in [`docs/phase-1-4-progress.md`](docs/phase-1-4-progress.md).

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

For real transcription, install `backend/requirements-worker.txt`, set `ASR_PROVIDER=faster_whisper` and optionally `ASR_MODEL` to a local CTranslate2 model directory or a Hugging Face CTranslate2 repository. The worker environment must provide FFmpeg for non-WAV or non-16 kHz mono input.

Open `http://127.0.0.1:5000` and sign in with the account created by `create-user`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests -q
cd frontend
npm run typecheck
npm run build
```

Current result: **9 backend tests pass**; frontend typecheck and production build pass. The tests cover auth/CSRF, API tokens, station RBAC and claims, upload validation, idempotency, daily quota, cross-user access, cancel/retry and the full fake-ASR job → transcript → public broadcast flow.

## Configuration

Copy `.env.example` to `.env` and adjust. Key settings:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL URL in production; SQLite default for local development |
| `STORAGE_BACKEND` | `local` for development, `s3` for Neon Object Storage / R2 / S3-compatible storage |
| `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY` | Object-storage credentials; never commit them |
| `MAX_AUDIO_BYTES`, `MAX_STORAGE_BYTES`, `MAX_AUDIO_DURATION_SECONDS` | Hard upload limits |
| `DAILY_JOB_LIMIT`, `DAILY_USER_JOB_LIMIT` | Workspace and per-user daily processing limits |
| `RETENTION_DAYS` | Original-audio retention target |
| `ASR_PROVIDER` | `unavailable`, `fake` (tests only), or `faster_whisper` |
| `ASR_MODEL` | Model repository or local CTranslate2 model directory |
| `SESSION_COOKIE_SECURE` | Set to `1` behind HTTPS in production |

## Remote deployment

The intended free-tier topology from the Phase 0 report is:

- **Render Free Web Service** — Flask API + built React SPA (Dockerfile included; `render.yaml` blueprint included).
- **Neon Free PostgreSQL** — `DATABASE_URL`; run `flask --app wsgi db upgrade` and seed.
- **Neon Object Storage** (or approved R2 profile) — set `STORAGE_BACKEND=s3` and the S3 variables.
- **Modal Starter / Daytona CPU sandbox** — run the worker with `ASR_PROVIDER=faster_whisper`.

**Live deployment:** https://tuniradio.onrender.com (Render Free, Frankfurt) connected to Neon Postgres + Neon Object Storage and a Modal CPU worker. The real end-to-end acceptance path (upload → storage → job → Modal Whisper-small TN → transcript → public retrieval) passed. See [`docs/live-deployment.md`](docs/live-deployment.md) for resources, test IDs and remaining limitations (notably the hourly sweeper/manual worker trigger rather than an immediate Flask trigger).

## Key limitations at this stage

- Remote on-demand worker scheduling/triggering is not wired yet; `flask worker-once` is the worker entry point.
- The S3/Neon Object Storage code path has not been tested against a live bucket because credentials are unavailable.
- Topic classification, entity extraction, summaries and collaboration recommendations are Phase 5/6 and are not faked in the UI.
- The default development `ASR_PROVIDER=unavailable` refuses to invent a transcript. Use `fake` only for pipeline tests.
- TuniSpeech large-v2 is research/non-commercial (CC-BY-NC-4.0); do not use it as the production model without a licence decision.
- LinTO was removed from the Daytona sandbox at the owner's request; the prior `/root/voice` Tandim ASR service is therefore not usable as before. Its code and local LLM remain.
