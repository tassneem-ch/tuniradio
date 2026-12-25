# TuniRadio — Live Deployment Status

**Date:** 25 December 2026
**Status:** Live on Render + Neon + Modal; real end-to-end acceptance completed.

## Live endpoints

| Component | Endpoint / resource | Notes |
|---|---|---|
| Web app / API | https://tuniradio.onrender.com | Render Free web service, Frankfurt, Docker, single instance |
| Health | https://tuniradio.onrender.com/healthz | |
| Readiness | https://tuniradio.onrender.com/readyz | Checks Neon Postgres connectivity |
| Database | Neon project `cool-sky-56775750` (`TuniRadio`), branch `production` (`br-divine-resonance-bh6y2etp`) | `aws-eu-central-1`, PostgreSQL 18 |
| Object storage | Neon Object Storage bucket `tuniradio-audio` (private) | Same Neon branch; presigned PUT/GET verified |
| Worker | Modal app `tuniradio-worker` | CPU worker with `faster-whisper`; hourly `sweep` + manual `process_one` |

## Deployment wiring

- GitHub repository: https://github.com/tassneem-ch/tuniradio (public; needed because Render's Git connection could not read the private repo).
- Render service id: `srv-dcncej2vcj2c73d9a7t0`.
- Render environment variables are set (values not stored in git): `DATABASE_URL`, `S3_*`, `SECRET_KEY`, limits and quotas. `DATABASE_URL` uses the Neon pooled endpoint; `DATABASE_URL_UNPOOLED` exists locally for direct tooling.
- `backend/app/config.py` loads repo-root `.env.local` then `.env` (existing process environment still wins) and maps Neon's `AWS_*` storage variables to the application's `S3_*` settings. It also pins `postgresql+psycopg://` for SQLAlchemy.
- The Docker CMD runs `flask db upgrade`, `flask seed`, then Gunicorn. The database migrated and seeded automatically on the first successful Render start.
- Admin account was inserted with an Argon2id hash. Its generated password is in the local, gitignored `.admin-credentials.txt`; it is not in git or the container image.
- Modal secret `tuniradio-env` contains the Neon database URL, `AWS_*` object-storage variables and ASR settings; it is mounted only into the worker.
- Modal model cache volume: `tuniradio-model-cache` (`HF_HOME=/cache/huggingface`).

## Acceptance test executed remotely

1. Logged in through the Render API as the admin user.
2. Selected the seeded station `radio-nationale`.
3. Requested an upload ticket; the signed PUT went directly to Neon Object Storage in `eu-central-1`.
4. Completed the upload; a job was created (`202`) with a public broadcast.
5. Invoked the Modal worker with `python -m modal run backend/modal_worker.py::process_one`.
6. Worker downloaded the original from Neon storage, normalised it with FFmpeg, ran Whisper-small TN CT2, and saved a completed transcript/segment + model run.
7. Retrieved the completed job and public broadcast transcript through Render; downloaded the original through a short-lived Neon storage URL (HTTP range GET verified).

**Test job:** `44aeb8f7-3632-46c3-a4e4-8306219da616`
**Public broadcast:** `322952b9-b1ba-4b23-af2b-a99b10e4d558`
**Transcript:** one segment, duration 15,000 ms; Arabic/French code-switched text returned.

A first worker attempt exposed an upstream dependency mismatch: `faster-whisper 1.2.1` passes `metadata_errors` to `av.open`, which PyAV 19 removed. The worker image now pins `av>=11,<19`; the retry completed successfully.

## Remaining limitations

1. **No immediate worker trigger from Flask yet.** A job is processed immediately only when `process_one` is invoked manually; the deployed Modal `sweep` runs hourly. Wiring a Flask → Modal authenticated trigger is the next reliability improvement.
2. **CPU ASR only.** The live worker uses Whisper-small TN on 4 CPU cores / 8 GB. Jais-ASR remains a GPU/L4 benchmark candidate.
3. **Admin credentials** are in the local gitignored file; change/rotate before sharing access. There is no password-change endpoint yet.
4. **S3 lifecycle/retention cleanup** and browser E2E automation are still pending.
5. Local direct PostgreSQL connections from this Windows network reset (`ECONNRESET`) even though Render/Modal connect fine; migrations and SQL validation should use Render/Neon tooling or a working network path.
