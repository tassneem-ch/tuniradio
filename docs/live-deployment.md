# TuniRadio — Live Deployment Status

**Date:** 26 December 2026
**Status:** Live on Render + Neon + Modal; real end-to-end acceptance completed for Phases 1-4 and Phase 5 deterministic analysis; automatic Flask -> Modal triggering verified live.
**Progress detail:** [`phase-5-progress.md`](phase-5-progress.md) covers Phase 5 analysis, CORS and trigger verification.

## Live endpoints

| Component | Endpoint / resource | Notes |
|---|---|---|
| Web app / API | https://tuniradio.onrender.com | Render Free web service, Frankfurt, Docker, single instance |
| Health | https://tuniradio.onrender.com/healthz | |
| Readiness | https://tuniradio.onrender.com/readyz | Checks Neon Postgres connectivity |
| Database | Neon project `cool-sky-56775750` (`TuniRadio`), branch `production` (`br-divine-resonance-bh6y2etp`) | `aws-eu-central-1`, PostgreSQL 18 |
| Object storage | Neon Object Storage bucket `tuniradio-audio` (private) | Same Neon branch; presigned PUT/GET verified |
| Worker | Modal app `tuniradio-worker` | CPU worker with `faster-whisper`; authenticated trigger calls `process_one.spawn()`; hourly `sweep` remains a recovery path |

## Deployment wiring

- GitHub repository: https://github.com/tassneem-ch/tuniradio (public; needed because Render's Git connection could not read the private repo).
- Render service id: `srv-dcncej2vcj2c73d9a7t0`.
- Render environment variables are set (values not stored in git): `DATABASE_URL`, `S3_*`, `SECRET_KEY`, limits and quotas. `DATABASE_URL` uses the Neon pooled endpoint; `DATABASE_URL_UNPOOLED` exists locally for direct tooling.
- `backend/app/config.py` loads repo-root `.env.local` then `.env` (existing process environment still wins) and maps Neon's `AWS_*` storage variables to the application's `S3_*` settings. It also pins `postgresql+psycopg://` for SQLAlchemy.
- The Docker CMD runs `flask db upgrade`, `flask seed`, then Gunicorn. The database migrated and seeded automatically on the first successful Render start.
- Admin account was inserted with an Argon2id hash. Its generated password is in the local, gitignored `.admin-credentials.txt`; it is not in git or the container image.
- Modal secret `tuniradio-env` contains the Neon database URL, `AWS_*` object-storage variables, ASR settings and `TRIGGER_SHARED_SECRET`; it is mounted only into the worker/trigger.
- Render environment also has `MODAL_TRIGGER_URL` and `MODAL_TRIGGER_SECRET`; `MODAL_TRIGGER_TIMEOUT_SECONDS` defaults to 15 seconds so a Modal cold start does not abort the trigger. On job creation/retry Flask posts `{"job_id": ...}` with header `X-TuniRadio-Trigger`; a failed trigger only logs a warning and leaves the committed job queued for the hourly sweep.
- Modal model cache volume: `tuniradio-model-cache` (`HF_HOME=/cache/huggingface`).
- Neon Object Storage bucket `tuniradio-audio` CORS allows origins `https://tuniradio.onrender.com`, `http://localhost:5173`, `http://127.0.0.1:5000`; methods `GET, PUT, HEAD`; headers `*`; exposed headers `ETag, Content-Length, Content-Range, Accept-Ranges` (OPTIONS preflight verified 200).
- Phase 5 migration revisions `fa2946904f50` and `2cb6ccca2db0` were applied by Render startup; startup seed adds 11 topics and 3 source-backed gazetteer organizations.

## Acceptance test executed remotely

1. Logged in through the Render API as the admin user.
2. Selected the seeded station `radio-nationale`.
3. Requested an upload ticket; the signed PUT went directly to Neon Object Storage in `eu-central-1`.
4. Completed the upload; a job was created (`202`) with a public broadcast.
5. Invoked the Modal worker with `python -m modal run backend/modal_worker.py::process_one`.
6. Worker downloaded the original from Neon storage, normalised it with FFmpeg, ran Whisper-small TN CT2, and saved a completed transcript/segment + model run.
7. Retrieved the completed job and public broadcast transcript through Render; downloaded the original through a short-lived Neon storage URL (HTTP range GET verified).

## Phase 5 live verification (26 December 2026)

1. **Re-analysis of the existing broadcast** (`322952b9-b1ba-4b23-af2b-a99b10e4d558`) via `POST /api/v1/broadcasts/<id>/reanalyze` returned deterministic topics, 8 keywords, 3 extractive summaries and script-estimate languages.
2. **Automatic trigger test:** `POST /api/v1/jobs` returned 202 in 4.0 s for job `c354c906-462a-4b95-a930-33461acdbacb` (broadcast `beba9c02-1588-4059-ac43-9f0b34f92d89`). The job moved off `queued` after 6.8 s and completed in about 21 s with no manual Modal call, producing the same Phase 5 analysis fields (`business-entrepreneurship` topic, keywords, 3 summaries, language shares).
3. A prior job `fc45f057-d107-4a6c-a867-5b6f61f86aae` (broadcast `454d2966-c47d-465b-a990-d9ebce1bcb57`) was processed after the worker/trigger fixes and also persisted analysis.
4. Archive topic/language/transcript search filters, topics, entity catalog/detail and dashboard overview counts were checked against live data.

**Test job:** `44aeb8f7-3632-46c3-a4e4-8306219da616`
**Public broadcast:** `322952b9-b1ba-4b23-af2b-a99b10e4d558`
**Transcript:** one segment, duration 15,000 ms; Arabic/French code-switched text returned.

A first worker attempt exposed an upstream dependency mismatch: `faster-whisper 1.2.1` passes `metadata_errors` to `av.open`, which PyAV 19 removed. The worker image now pins `av>=11,<19`; the retry completed successfully.

## Remaining limitations

1. **CPU ASR only.** The live worker uses Whisper-small TN on 4 CPU cores / 8 GB. Jais-ASR remains a GPU/L4 benchmark candidate.
2. **Admin credentials** are in the local gitignored file; change/rotate before sharing access. There is no password-change endpoint yet.
3. **S3 lifecycle/retention cleanup** and browser E2E automation are still pending.
4. Local direct PostgreSQL connections from this Windows network reset (`ECONNRESET`) even though Render/Modal connect fine; migrations and SQL validation should use Render/Neon tooling or a working network path.
5. **Phase 5 analysis is deterministic and conservative:** keyword-taxonomy topics/keywords, script-share language mix, gazetteer-only entities (3 seeded organizations) and extractive summaries. It is labeled `auto_extracted`, not verified fact, and does not use paid LLM APIs. Archive search is still SQL ILIKE, not ranked full-text search.
6. The existing 15-second acceptance sample does not mention any seeded gazetteer organization, so live entity mention counts are zero; extraction is verified in tests with controlled text.
