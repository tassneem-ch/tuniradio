# TuniRadio — Phase 0 Research & Architecture Report

**Status:** Draft for architecture approval; **no implementation has started.**
**Date:** 25 December 2026
**Scope:** Research, architecture, database design, API/MCP design, roadmap and zero-cost feasibility.
**Initial geography:** Tunisia. The data model is country-agnostic so other countries can be added later.

> **Currency warning.** Free-tier limits, model licences and provider policies change frequently. Every quota in this report was checked against the cited source on 25 December 2026. Re-verify all quotas immediately before Phase 1 deployment and at the start of each later phase. This report does not guarantee that a provider will keep a free allowance.

---

## Executive summary

### What is feasible

TuniRadio can be built as a **modular monolith** with:

- **Flask** as the mandatory application framework, exposed through a thin ASGI host.
- **React + TypeScript** as a static single-page application served by that same backend.
- **PostgreSQL on Neon Free** as the single source of truth, including the job queue.
- **Neon Object Storage** (S3-compatible, 5 GB free) as the initial remote audio store.
- **Modal Starter** as the on-demand GPU worker, using only the recurring compute credit and no Model APIs.
- **MCP Python SDK** mounted at `/mcp` in the same service, calling the same service layer as Flask.

This architecture is genuinely **$0 for a small pilot** if the initial limits are kept: five 15-minute recordings per day, 30-minute maximum recording length, 30-day retention for original audio, and one GPU container at a time. The main reason this works is that audio goes **directly from the browser to object storage** using short-lived presigned URLs, and the worker downloads the original once and keeps derivatives ephemeral.

### What is not feasible

The strict $0 target is **not** compatible with unrestricted or high-volume use:

1. **There is no dependable, card-free, automated on-demand GPU service.** Hugging Face ZeroGPU is limited to Gradio Spaces and gives a free account only **5 GPU-minutes per day**. Kaggle and Colab are interactive notebooks, not production job runners. Modal provides **$30/month of compute credits**, but requires a payment method on file and a deliberately configured budget/spend limit. This is the one unavoidable card/billing risk in the recommended design.
2. **Object storage is the binding constraint, not the database.** A 15-minute 64 kbps MP3 is about **7.2 MB**. With 30-day retention, five recordings/day need about **1.08 GB** steady-state; twenty/day need **4.32 GB**. Neon Free includes only **5 GB** of object storage and **5 GB/month of public egress shared with Postgres**. Twenty/day is already at 86% of storage and exceeds the egress allowance once worker downloads and playback are counted. One hundred/day is far outside the free tier.
3. **Cloudflare R2 is not a strict-zero-billing solution.** R2 has a better free allowance (10 GB-month, free egress), but Cloudflare's billing policy and community guidance indicate that R2 activation generally requires a payment method, and **R2 has no hard spending cap** as of December 2026. Cloudflare budget alerts notify but do not stop usage. The checkout flow was not opened during this research; verify the card requirement before choosing R2. R2 is therefore an optional profile, not the default zero-card baseline.
4. **Some attractive ASR models cannot be default platform models.** FarukSTT uses a gated custom licence that permits personal/research use but requires written permission for commercial use or redistribution. TuniSpeech is CC-BY-NC-4.0 (non-commercial). The `oddadmix` code-switching model declares no licence. Only Apache-2.0 models are eligible for the default pipeline without further legal work.
5. **No model should be selected from published WER numbers alone.** The published figures come from different test sets and normalisation rules. Phase 4 must run a reproducible benchmark on manually checked Tunisian radio audio before fixing the default model.

### Recommended baseline

| Layer | Recommendation | Why |
|---|---|---|
| Backend/API/UI host | **Render Free Web Service**, one Docker service running a thin Starlette ASGI host with Flask (`WSGI`) for `/api` and `/` and the MCP SDK for `/mcp` | 750 instance hours/month covers one service; no card needed to start; one service can host both Flask and MCP without duplicating logic |
| Database | **Neon Free PostgreSQL** with SQLAlchemy 2 and Alembic | Real PostgreSQL features, scale-to-zero, no card, hard suspension at the free limit; 1 GB is enough for pilot transcripts/metadata |
| Object storage | **Neon Object Storage (S3-compatible)** | Same provider/project as the database, presigned PUT/GET, 5 GB free, no card, no billable overage |
| On-demand ASR compute | **Modal Starter, T4 for the interim small model, L4 for Jais-ASR if selected** | Per-second billing, scale-to-zero, scheduled sweeper, recurring $30/month compute credit; budget can be capped |
| Queue | **PostgreSQL `processing_jobs` table**, not Redis/Celery/RQ | Durable source of truth, `FOR UPDATE SKIP LOCKED`, leases, retries, no long-running worker or extra broker |
| ASR | Interim: **TheBiggyBang whisper-small-tunisian-derja-ct2** (Apache-2.0, 250 MB int8). Challengers in Phase 4 benchmark: **Jais-ASR** (Apache-2.0, ~11.4 GB bf16) and **LinTO** (Apache-2.0, CPU/Vosk) | Small Apache model for a fast end-to-end foundation; Jais is the strongest on paper for dialect coverage/code-switching but much heavier; LinTO is a low-resource baseline |
| Frontend | **React + TypeScript + Vite**, served as static files by Flask | No extra host initially; same-origin auth and CORS simplicity; can move to static hosting later if bandwidth requires |
| MCP auth | Scoped, hashed **API bearer tokens** verified by the MCP SDK `TokenVerifier`; optional OAuth 2.1 through Neon Managed Better Auth (beta) later | Works for headless agents and avoids building an authorisation server in Phase 7; a standards-based OAuth upgrade path exists without adding a new vendor |

### Decisions requested before implementation

1. Approve **Render + Neon (PostgreSQL + Object Storage) + Modal + React-in-Flask** as the Phase 1–4 baseline.
2. Approve the **zero-card storage profile** (Neon 5 GB) as the default, or explicitly choose the **R2 profile** (10 GB, free egress, payment method required, no hard cap, app-level quota + alerts).
3. Approve **Modal card-on-file with a $30 workspace budget and a $0 (or lowest permitted) spend limit**, and no Model APIs.
4. Approve the initial limits: **5 recordings/day workspace-wide, 2/user/day, 30 minutes maximum, 100 MB maximum, 30-day original-audio retention**.
5. Approve the **interim ASR model** and the Phase 4 benchmark plan; approve that FarukSTT/TuniSpeech are not default models unless permission/licence is resolved.
6. Approve **static bearer-token MCP auth for Phase 7**, with OAuth 2.1 as a later hardening step.
7. Approve the explicit **v1 exclusions**: no continuous capture, no automatic station monitoring, no mandatory diarization, no paid LLM API, no vector search until measured, no graph database, no audience statistics or ad prices.

**Bottom line:** A responsible $0 pilot is achievable. A promise of unlimited or 100-recordings-per-day free operation is not. The design below fails closed when quotas are exhausted and keeps submitted jobs recoverable.

---

## A. Project architecture

### A.1 Architectural principles

1. **Modular monolith, not microservices.** One repository, one deployable backend service, one database. The worker is separately deployed only because it needs different compute (GPU, ephemeral disk, longer timeout).
2. **PostgreSQL is the source of truth.** Jobs, leases, retries, transcripts, provenance and quotas live in the database. No message is considered delivered merely because it was published to a queue.
3. **On-demand compute only.** No always-on worker. Modal scales to zero. The backend may sleep on Render; a scheduled sweeper recovers pending work.
4. **Audio is not proxied through Flask.** The browser uploads directly to object storage with a short-lived presigned request. Flask stores metadata, validates authorisation/limits, and issues presigned URLs.
5. **One service layer.** Flask routes, MCP tools and worker entry points call the same Python service functions. There is no second implementation for MCP.
6. **Replaceable ASR.** A small adapter interface and a model registry isolate all model-specific code, pre-processing and output normalisation.
7. **Evidence before assertion.** Every extracted topic/entity/relationship/recommendation records its method, model run, evidence and verification status.
8. **Fail closed on money.** No paid fallback path exists in code. Provider quotas are mirrored in application counters. When capacity is unavailable, jobs wait in a recoverable state.
9. **Country-agnostic core.** `country_code` and region hierarchies exist outside Tunisia-specific assumptions. Taxonomy and station types are configurable reference data.

### A.2 System architecture diagram

```mermaid
flowchart LR
    subgraph Clients["Clients"]
        U["Browser<br/>React + TypeScript SPA"]
        A["External AI agent / MCP client"]
    end

    subgraph Render["Render Free Web Service — one always-free service, one Uvicorn process"]
        H["Thin Starlette ASGI host"]
        F["Flask app factory + blueprints<br/>/api/v1/*, static SPA, /healthz"]
        M["MCP Python SDK server<br/>/mcp — Streamable HTTP"]
        S["Shared service layer<br/>auth, stations, audio, jobs, search,<br/>intelligence, collaborations"]
        H --> F
        H --> M
        F --> S
        M --> S
    end

    subgraph Neon["Neon Free project (one region, aligned with Render)"]
        DB[("PostgreSQL<br/>source of truth + job queue")]
        OBJ[("Object Storage<br/>private audio bucket")]
    end

    subgraph Modal["Modal Starter — on-demand, scale-to-zero"]
        CRON["Hourly sweeper<br/>(CPU, no GPU unless jobs exist)"]
        WEB["Authenticated trigger endpoint"]
        GPU["T4 / L4 GPU container<br/>FFmpeg + ASR adapter + deterministic analysis"]
    end

    U -->|"HTTPS: session cookie or API token"| H
    A -->|"HTTPS: bearer token"| M
    S -->|"SQLAlchemy 2"| DB
    S -->|"presign PUT/GET, metadata"| OBJ
    U -->|"direct presigned PUT/GET"| OBJ
    S -.->|"best-effort job trigger"| WEB
    WEB --> GPU
    CRON -->|"claim QUEUED / expired jobs"| DB
    CRON --> GPU
    GPU -->|"claim + lease; write transcript/results"| DB
    GPU -->|"download original once (read-only credential)"| OBJ
```

**Why a combined ASGI host?** Render grants 750 free instance hours per workspace per calendar month. One free service can run for the whole month (744 hours at most); two busy free services cannot. Mounting the MCP SDK's Streamable HTTP Starlette app at `/mcp` and Flask through `WSGIMiddleware` at `/` keeps one service, one deploy, one process, and direct access to the shared service layer. Flask remains the application framework for every business endpoint. The Starlette/Uvicorn layer is only a transport adapter. If the combined process proves unstable or exceeds 512 MB, the fallback is a separate MCP service only after a free host with a separate quota is verified; that is not the baseline.

### A.3 Component responsibilities

| Component | Responsibilities | Explicitly not responsible for |
|---|---|---|
| React SPA | Auth screens, dashboard, station directory, recorder/upload UI, job progress, archive, transcript viewer, analysis, collaboration UI | Business rules, quota decisions, direct database/storage credentials |
| Starlette ASGI host | Route `/mcp` to MCP app; route everything else to Flask; lifespan management for MCP session manager; one Uvicorn worker | Business logic |
| Flask app factory | Configuration, extensions, blueprint registration, error handlers, logging, security headers, static SPA fallback | Long-running processing |
| Flask blueprints | HTTP validation, authz, status codes, response serialisation | Direct model calls, ad-hoc SQL in handlers |
| MCP server | Typed tools/resources, token verification, scope checks, structured errors; calls the same services | Duplicate search or job logic; audio processing |
| Service layer | Transactions, idempotency, quota checks, visibility rules, orchestration, recommendation scoring, search | HTTP or MCP transport details |
| Repositories / Unit of Work | Query encapsulation, locking helpers, pagination | Business policy |
| Modal trigger endpoint | Authenticate internal caller, start/claim the requested job if capacity allows | Accept user traffic directly |
| Hourly sweeper | Find `QUEUED` jobs, expired leases and retryable failures; spawn processing | Continuous polling every few seconds |
| Modal GPU container | Download original, probe/validate, normalise, chunk, ASR, deterministic analysis, save results transactionally, update job | Public API, auth, permanent audio storage |
| Neon PostgreSQL | Relational truth, constraints, FTS indexes, job leases, audit, quotas | Binary audio storage |
| Neon Object Storage | Immutable original audio objects, private bucket | Job state, transcripts |

### A.4 End-to-end upload and processing sequence

```mermaid
sequenceDiagram
    autonumber
    participant U as User / Browser
    participant F as Flask API
    participant DB as Neon PostgreSQL
    participant O as Neon Object Storage
    participant T as Modal trigger
    participant W as Modal GPU worker
    participant S as Modal hourly sweeper

    U->>F: POST /api/v1/audio/uploads (metadata, size, type, rights attestation)
    F->>F: Validate session, role, limits, storage headroom
    F->>DB: INSERT audio_files (status=awaiting_upload, retention_until)
    F-->>U: 201 {audio_id, upload_url, headers, expires_at}
    U->>O: PUT original audio (direct, presigned; no Flask proxy)
    U->>F: POST /api/v1/jobs (audio_id, station, broadcast metadata, Idempotency-Key)
    F->>O: HEAD object (existence, size)
    F->>DB: Tx: mark audio uploaded; INSERT processing_jobs (QUEUED); INSERT job_event; increment usage counters
    F-->>U: 202 {job_id, status=QUEUED, poll_after_seconds}
    F--)T: Best-effort POST {job_id} + HMAC (short timeout; failure ignored)
    T->>W: Spawn processing for job if not already claimed
    S->>DB: Hourly: find queued jobs and expired leases
    S->>W: Spawn processing for each candidate job
    W->>DB: Claim job FOR UPDATE SKIP LOCKED; set PROCESSING, lease, heartbeat
    W->>O: Download original once (read-only credential)
    W->>W: ffprobe validate → normalise → VAD/chunk → ASR → analysis
    W->>DB: Tx: write transcripts, segments, topics, mentions; job=COMPLETED; job_event
    W->>O: (No normalised/chunk audio persisted; temp disk released)
    loop Polling with backoff
        U->>F: GET /api/v1/jobs/{id}
        F-->>U: status, progress, result links or error
    end
```

### A.5 Job state model and recovery

```mermaid
stateDiagram-v2
    [*] --> QUEUED: job accepted (after upload)
    QUEUED --> PROCESSING: worker claims lease
    QUEUED --> CANCELLED: user cancels before claim
    PROCESSING --> TRANSCRIBING: validated + normalised + chunked
    TRANSCRIBING --> ANALYZING: transcript saved
    ANALYZING --> COMPLETED: analysis saved; job closed
    PROCESSING --> QUEUED: transient failure; attempts below max; backoff
    TRANSCRIBING --> QUEUED: transient failure; attempts below max; backoff
    ANALYZING --> QUEUED: transient failure; attempts below max; backoff
    PROCESSING --> FAILED: permanent failure or attempts exhausted
    TRANSCRIBING --> FAILED: permanent failure or attempts exhausted
    ANALYZING --> FAILED: permanent failure or attempts exhausted
    PROCESSING --> CANCELLED: cancel_requested_at seen at checkpoint
    TRANSCRIBING --> CANCELLED: cancel_requested_at seen at checkpoint
    ANALYZING --> CANCELLED: cancel_requested_at seen at checkpoint
    FAILED --> QUEUED: explicit admin/owner retry (new attempt)
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
```

- `PENDING` is reserved for an upload ticket that has not yet become a job. A submitted job starts at `QUEUED`.
- The worker acquires a job with `SELECT ... FOR UPDATE SKIP LOCKED`, sets `locked_by`, `locked_at`, `lease_expires_at` and a heartbeat. A lease that expires without heartbeat can be reclaimed.
- Retries use exponential backoff with jitter, maximum 3 attempts by default. Transient failures return to `QUEUED` with `last_error`; permanent failures become `FAILED`. There is no separate broker dead-letter queue; `job_events` plus `failure_class=permanent` provides the dead-letter record.
- `cancel_requested_at` is checked between stages and between ASR chunks; cancellation is best effort during a single model call.
- Duplicate protection: unique `(requested_by, idempotency_key)`; worker re-checks job status inside the claim transaction; `model_runs` and transcript writes are idempotent on `(job_id, stage, attempt)`.
- A job that cannot run because the Modal quota is exhausted stays `QUEUED` with `blocked_reason=quota_exhausted` and `next_attempt_at` set to the next quota period. It is not deleted and not silently marked failed or paid.

### A.6 Deployment topology

| Environment | Compute | Database/storage | Notes |
|---|---|---|---|
| Production | Render Free web service (Docker, Uvicorn, 1 worker) | Neon Free project, primary branch | Region alignment: Render Frankfurt (or nearest available) with Neon `aws-eu-central-1` (Frankfurt) and Modal EU region where available |
| Worker | Modal app, `min_containers=0`, `max_containers=1` for GPU; scheduled sweeper hourly | Same Neon project; read-only object-storage credential | No always-on GPU |
| Preview/development | Local dev only for coding; remote staging can use a Neon preview branch with a tiny fixture set | Neon branch (no large audio) | Deployment/runtime acceptance tests run against remote services, never a local worker |
| Frontend | Built into backend image and served by Flask | — | Optional later: Cloudflare Pages / Render static site if backend bandwidth becomes a constraint |

---

## B. Infrastructure research

### B.1 Classification of "free"

| Class | Meaning | Examples (Dec 2026) | Use in baseline? |
|---|---|---|---|
| Permanently free standing quota | No end date, usage limited; may still require card or suspend at limit | Render 750 h/month, Neon Free, Oracle Always Free, R2 10 GB-month (card required) | Render, Neon yes; Oracle evaluated; R2 optional |
| Recurring monthly/daily quota | Free allowance resets each period; overage may bill or suspend | Modal $30/month compute credit, HF ZeroGPU 5 min/day, Fly $5/month, R2 monthly free tier | Modal yes, with budget cap; HF ZeroGPU no |
| Promotional credit | One-off or time-limited credit | Fly $1 for 7 days, Oracle $300 trial, Koyeb Pro signup credit | Not relied on |
| Academic/research credits | Application/approval; not guaranteed or recurring | Research credit programs from cloud providers | Not relied on |
| Experimental/interactive | Notebook or demo environment, no production API/SLA, usage limits fluctuate | Kaggle Notebooks, Google Colab free, HF ZeroGPU Gradio demos | Not production infrastructure |

### B.2 Complete architecture alternatives

#### Alternative 1 — Recommended: Lean managed PaaS + Neon + on-demand Modal

- **Backend/MCP:** Render Free web service.
- **DB/storage:** Neon Free PostgreSQL + Neon Object Storage.
- **GPU:** Modal Starter.
- **Frontend:** React static build served by Flask.
- **Queue:** PostgreSQL job table.
- **Card requirements:** Modal only. Render and Neon can be used without a card (Render may suspend rather than bill at bandwidth limit; Neon suspends at free limits).
- **Hard caps:** Neon is hard-suspended at limits; Modal can be budget/spend capped; Render suspends without a payment method; no R2.
- **Best for:** small pilot at five 15-minute recordings/day; lowest billing risk while still allowing automated GPU processing.
- **Weaknesses:** 5 GB object storage and 5 GB/month egress are tight; cold starts (Render ~1 minute; Modal model load); Modal $30 credit is a monthly allowance, not a permanent guarantee; Modal card required.

#### Alternative 2 — Stronger storage: Render + Neon DB + Cloudflare R2 + Modal

- Same as Alternative 1, but audio in **R2 Standard** (10 GB-month, 1M Class A, 10M Class B, free egress).
- **Card requirements:** Modal and Cloudflare (R2 activation requires a payment method).
- **Hard caps:** Modal can be capped; **R2 cannot**. Cloudflare budget alerts are informational and do not pause buckets; Workers/Durable Objects spend limits do not cover R2.
- **Best for:** 20 recordings/day at 15 minutes, or fewer longer recordings, where 5 GB storage/egress is insufficient and the operator accepts a payment-method risk.
- **Mitigations if chosen:** application hard quota at ~8 GB (80% of 10 GB), refuse new uploads at quota; request-size/operation limits; Cloudflare budget alerts; periodic R2 GraphQL usage pull; read-only public access disabled; no public bucket; ops runbook to disable R2 tokens if anomalous usage.
- **Verdict:** technically better storage, but does **not** satisfy "no automatic paid fallback" as strictly as Neon. Keep as an explicit optional profile, not default.

#### Alternative 3 — Single always-free VM: Oracle Cloud Always Free A1 + Docker + Modal

- **Backend/MCP/DB/storage:** one Oracle Always Free Ampere A1 VM (up to 2 OCPU / 12 GB RAM; 1,500 OCPU-hours and 9,000 GB-hours/month; 200 GB block volume), running Docker Compose with Flask/MCP, Caddy, self-hosted PostgreSQL, and local audio files.
- **GPU:** Modal for ASR, or CPU-only ASR on the VM (slow; not suitable for Jais).
- **Card requirements:** Oracle sign-up typically requires payment verification; Modal requires a card.
- **Pros:** far more storage (200 GB) and RAM; no 5 GB object limit; single provider for app/data; 10 TB/month outbound.
- **Cons:** 24/7 operations burden (OS patching, TLS, backups, Postgres security, disk failure); Oracle may reclaim idle Always Free compute if CPU/network/memory stay below thresholds over 7 days; capacity errors are common; no managed backups; home-region constraints; not aligned with "minimal ops" or "no personal server" spirit; egress/security are your responsibility.
- **Verdict:** viable only for an operator who wants to run infrastructure. Not recommended for Phase 1.

#### Alternative 4 — Supabase for DB/storage/auth + Render + Modal

- **DB/storage/auth:** Supabase Free (500 MB database, 1 GB file storage, 5 GB egress, pauses after 1 week inactivity; 50k MAU; OAuth 2.1 server available).
- **Backend:** Render; **GPU:** Modal.
- **Pros:** built-in auth/OAuth 2.1 for MCP; generous MAU; integrated storage.
- **Cons:** 500 MB DB and 1 GB storage are smaller than Neon's 1 GB + 5 GB; project pausing after one week of inactivity can surprise a low-traffic pilot; storage 1 GB holds only about 139 recordings at 7.2 MB.
- **Verdict:** rejected for baseline. Reconsider only if OAuth 2.1/MCP identity becomes the dominant requirement and audio is moved elsewhere.

#### Alternative 5 — Hugging Face Spaces / ZeroGPU only (rejected)

- **Free account in Dec 2026:** static Spaces are free; creating Gradio/Docker Spaces on compute requires PRO/Team. Free personal accounts can host at most 2 Gradio Spaces on ZeroGPU (verified email, account older than 30 days). ZeroGPU is Gradio-only and gives a free account **5 GPU-minutes/day** (2 unauthenticated, 40 PRO).
- **Why rejected:** cannot run an arbitrary Flask/Docker backend on the free plan; cannot host persistent storage; no durable job API; quota is per account, so the service would have only 5 GPU-minutes/day; default GPU call is 60 s; no background worker.
- **Possible use:** optional public Gradio demo or occasional benchmark, not production.

### B.3 Hosting/backend comparison

| Provider | Free compute | Card? | Sleep/cold start | Persistent disk | Worker/cron | Hard billing cap? | Verdict |
|---|---|---|---|---|---|---|---|
| Render | 1 web service: 0.1 CPU, 512 MB RAM; 750 instance h/workspace/month; 5 GB outbound; 500 build min | No card needed to start; adding card enables overage billing and prevents suspension | Spins down after 15 min without inbound HTTP/WebSocket; ~1 min wake | No on free | No free background workers/cron; one-off jobs not supported on free | Without card: suspend at limits; with card: bandwidth/build overage billed | **Selected** for single Flask+MCP service |
| Koyeb | 1 free web instance: 512 MB, 0.1 vCPU, 2 GB SSD; one per org; scale to zero after 1 h | Reports indicate card and Pro plan at signup, then downgrade to Starter; verify | 1 h idle; cold start 1–5 s typical | No volumes on free | Workers not allowed on free instance | Free instance itself never charged; extra instances bill | Viable alternative; signup/card friction and no workers; not selected |
| Fly.io | Free plan: $1 credit, 7 days, no card; $5/month usage with card; up to 3 Machines | Card for recurring $5; without card stops | Autostop configurable | Up to 5 GB volumes | Machines can run workers | **No**: over $5 auto-moves to Developer and bills whole month | Not selected; violates strict cap |
| Oracle Always Free | 2 OCPU / 12 GB A1 (1,500 OCPU-h + 9,000 GB-h/month); 2 AMD micro; 200 GB block; 10 TB egress | Payment verification typical | Always-on VM (can be reclaimed if idle thresholds met) | 200 GB block | Can run anything, but you operate it | No bill on Always Free, but capacity/account risk | Alternative 3; too much ops for baseline |
| HF Spaces | Static free; Gradio/Docker compute requires paid plan; 2 ZeroGPU Gradio Spaces for eligible free accounts | No for ZeroGPU; paid plan for Docker/CPU | Free hardware sleeps after inactivity | No persistent disk | Not suitable | No paid overage beyond quota? PRO can extend | Rejected |

Render's free Postgres expires after 30 days and is deleted after a 14-day grace period; it is not used. Render Key Value is in-memory only and not a durable queue.

### B.4 On-demand GPU/compute comparison

| Provider | Free offering | Hardware | Limits/caveats | Card? | Suitable as production ASR worker? |
|---|---|---|---|---|---|
| **Modal Starter** | $30/month compute credits; T4 $0.000150/s; L4 $0.000206/s; CPU $0.0000131/core/s; RAM $0.00000222/GiB/s | T4 16 GB, L4 24 GB, A10, A100, H100, B200 etc. | Credit resets monthly; T4/L4 likely; cold start/model load billed; 60 s default keep-alive billed; Model APIs not covered by credits; payment method required; workspace budget/spend limit can stop workloads | **Yes** | **Yes**, with budget cap, one GPU container, and quota guard |
| **HF ZeroGPU** | 5 min/day free account; 2 min unauth; 40 min PRO; half/full RTX Pro 6000 Blackwell | Shared dynamic GPU | Gradio SDK only; default 60 s/call; per-account daily quota; no durable job/queue; free accounts max 2 Spaces; not a REST worker | No for ZeroGPU | No for core platform; optional demo |
| **Kaggle Notebooks** | ~30 GPU-hours/week (T4 x2; P100 retired 15 Sep 2026); ~20 TPU-hours/week; 12 h max session | 2× T4 16 GB, 4 CPU, 29 GB RAM | Interactive/notebook lifecycle; no production API/SLA; scheduling/automation limited; outputs not a job system | Kaggle account/phone verification | No; suitable for model experiments/benchmarks |
| **Google Colab free** | Free GPU/TPU subject to availability; limits unpublished and fluctuating | Varies | Max 12 h; idle termination; prohibits non-interactive web-service/remote-control use on free tier; no SLA | Google account | No for production; possible manual experiments |
| **Oracle Always Free** | No GPU in Always Free | CPU only (A1) | CPU ASR may run small models but slow; idle reclamation; VM ops | Verification | Fallback CPU worker only if operator accepts VM ops |
| **Fly.io / Koyeb** | CPU only on free tiers; no free GPU | CPU | No free GPU; Fly overage auto-bills | Yes for Fly | Not as GPU worker |

**Conclusion:** Modal is the only free-tier provider reviewed that offers automated, API-driven, per-second GPU compute with a recurring allowance and a configurable cap. The cost of that choice is a payment method and the need to configure budgets before the first GPU call.

### B.5 Database, storage and queue comparison

| Service | Free allowance | Card? | Hard stop at free limit? | Strengths | Weaknesses / verdict |
|---|---|---|---|---|---|
| **Neon Free** | 1 GB Postgres/project (20 GB account cap); 100 CU-h/project/month; 5 GB egress/project; 5 GB object storage/project; scale-to-zero 5 min; 100 projects; 10 branches; 1 manual snapshot | No | **Yes**: compute/egress suspended; storage writes fail; no bill on Free | Real Postgres, branches, S3-compatible object storage, no card, predictable suspension | 5 GB egress shared with object downloads; 1 GB DB; 5 min scale-to-zero can be woken by cron; **Selected** |
| **Supabase Free** | 500 MB DB; 1 GB storage; 5 GB egress; 50k MAU; OAuth 2.1 server; pauses after 1 week inactivity; 2 active projects | No? (free plan) | Paused/limited; no overage billing without upgrade | Auth + OAuth 2.1 + storage + DB | Too small for audio; pause on inactivity; rejected baseline |
| **Cloudflare R2** | 10 GB-month storage; 1M Class A; 10M Class B; free egress; Standard only | **Generally yes** (Cloudflare billing policy/community guidance; verify checkout) | **No hard cap**; budget alerts only; overage billed | Best storage/egress allowance; S3 API | Card + uncapped overage risk; optional profile |
| **Cloudflare D1** | 5 GB total; 5M rows read/day; 100k rows written/day; 10 DBs; SQLite | Cloudflare account | Query errors at daily limit; storage write failures | Edge SQLite, cheap | No native SQLAlchemy/Postgres FTS/pg_trgm; D1 HTTP API adds glue; not chosen |
| **Render Postgres** | 1 GB, expires after 30 days, no backups | No | Expiry/deletion | Same platform as backend | Expiry makes it unusable; rejected |
| **Cloudflare Queues** | 10k operations/day; 24 h message retention; Workers Free | Cloudflare account | Ops errors | Edge queue | Worker-only producer/consumer; 24 h retention; not source of truth; rejected for baseline |
| **Celery/RQ/Dramatiq + Redis** | Depends on separate free Redis; Render Key Value in-memory 25 MB | Varies | Broker can lose data | Mature task libraries | Requires long-running worker; broker adds provider; duplicate truth; rejected |
| **PostgreSQL job table** | Included in Neon | No | Same as DB | Durable, transactional, lease/retry, no extra service | Must implement claim/lease/retry correctly; **Selected** |

**Why not Cloudflare D1?** TuniRadio needs relational integrity, Postgres full-text/trigram indexes, JSONB, partial indexes, and SQLAlchemy/Alembic. D1 would require a different access layer and would not run the same SQLAlchemy models without a new dialect. It is not worth the trade-off for a small pilot.

**Why not Celery/RQ?** All three require a continuously running worker process and usually a broker. Render free does not provide free background workers, and a broker would be only a delivery mechanism, not the source of truth. A Postgres job table with `SKIP LOCKED`, leases and a serverless sweeper better matches on-demand execution.

### B.6 Neon egress and cron design (important)

Neon Free compute scales to zero after 5 minutes of inactivity. A Modal sweeper that queries PostgreSQL every 5 minutes would keep the database awake almost continuously, consuming roughly `0.25 CU × 730 h = 182.5 CU-hours/month` — above the 100 CU-hour free allowance. Therefore:

- The Modal sweeper runs **hourly**, not every few minutes. A five-minute wake per hour at 0.25 CU is about `0.25 × 24 × 5/60 × 30 ≈ 15 CU-h/month` before user traffic.
- Immediate processing is triggered by Flask after commit (best-effort). If that trigger fails, the hourly sweeper recovers the job. A poll of a `QUEUED` job may also re-trigger if it is old enough, because the database is already awake for that request.
- Neon compute is configured at **0.25 CU** (minimum) for most of the pilot to stretch 100 CU-hours to 400 active hours. Autoscaling above 0.25 CU must be a deliberate decision after profiling.
- The worker downloads each original once and processes all chunks from local temp storage; it does not fetch the same object per chunk.
- No polling loop from an always-on client. Job progress uses backoff (e.g., 2 s, 4 s, 8 s, then 15–30 s).

### B.7 Zero-cost and billing-risk controls by provider

| Provider | Control | Enforced by |
|---|---|---|
| Modal | Workspace budget = $30 gross usage; spend limit = $0 or lowest permitted; no Model APIs; no H100/A100; max 1 GPU container; `min_containers=0`; short keep-alive; per-job and monthly GPU-second cap in app; alert at 70/90% | Modal + app |
| Neon | App refuses uploads at 4.0 GB object storage (80% of 5 GB); app refuses new jobs at egress/job thresholds; 30-day retention cleanup; DB 0.25 CU; hourly sweeper; monitor CU-hours and egress daily during pilot | Neon + app |
| Render | One service only; no card on file if possible; no keep-alive pings; monitor outbound bandwidth (5 GB) and instance hours; static assets cached; audio never proxied | Render + app |
| R2 (if chosen) | App hard quota at 8 GB; Cloudflare budget alerts; usage polling; no public bucket; kill-switch token; explicit operator approval | App + operator (no provider hard cap) |
| HF ZeroGPU (if used for demo) | No production dependency; daily quota visible | Provider quota |
| Kubernetes/other | Not used | — |

**Residual risk:** no free provider offers a contractual SLA. Modal budgets and Neon suspension protect against most overage, but reporting delays and provider policy changes can still create a short window of risk. The app must not contain any code path that silently enables a paid plan or paid provider.

---

## C. ASR research

### C.1 Requirements

- Tunisian Derja and Modern Standard Arabic.
- French and English words mixed mid-sentence; code-switching.
- Tunisian names, organisations, places.
- Radio conditions: studio/phone/field, music beds, compression, noise, multiple speakers.
- Reasonable CPU/GPU footprint under the free compute quota.
- A licence that permits hosting and processing user-submitted audio without a paid commercial licence.
- Timestamp support where available; word/segment confidence where meaningful.
- Replaceable behind an adapter; model/version recorded in `model_runs`.

### C.2 Candidates (checked 25 December 2026)

| Model | Base / architecture | Params / download | Licence | Hardware | Published performance claims (self-reported; not comparable across rows) | Assessment |
|---|---|---|---|---|---|---|
| **LinTO ASR Arabic Tunisia v0.1** | Kaldi TDNN / Vosk + SRILM LM; also Android/RPi variant | ~0.8 GB repository | **Apache-2.0** | CPU; small GPU optional | WER/CER: TARIC 16.06/10.60; TunSwitchCS 20.51/17.72; TunSwitchTO 22.54/11.13; YouTube_TNScrapped 37.51/25.39 | Established, permissive, low-resource; some code-switch capability; good baseline/challenger. Word error can be lower than small Whisper while CER is higher, so evaluate both with consistent normalisation. |
| **FarukSTT** | Whisper large-v3 fine-tune | 1.54 B params; F32 safetensors ~6.17 GB | **Custom/gated "other"**: free for personal/research; commercial use, redistribution or shipping in a product requires written permission | GPU (fp16 ~3–4 GB; F32 larger); T4/L4 feasible | 31.99% WER on its own `tunisian-asr-cleaned` validation split | Strong Derja focus, but **not default-eligible** without written permission from the author. Gated access. Could be researcher-provided for benchmark only. |
| **Jais-ASR** | Jais-ASR / Jais-3-4B-based; custom code; vLLM plugin | **5.72 B params; bf16 ~11.4 GB** | **Apache-2.0** | Needs bf16 GPU with ≥12 GB VRAM; **L4 24 GB** or better; T4 16 GB is not a good fit (no native bf16) | 22.85% macro WER / 8.37% CER on the Open Universal Arabic ASR Leaderboard (six datasets; includes 19 dialects; Casablanca 8-dialect set 46.56% WER) | Strongest on-paper candidate for dialect coverage, code-switching, language/dialect labels, no-speech refusal and diacritisation. Heavy: large download, cold start, L4 cost; must be benchmarked on Tunisian radio, not assumed. |
| **TheBiggyBang whisper-small-tunisian-derja-ct2** | Whisper-small, full fine-tune, CTranslate2 int8 | 242 M; **~250 MB** int8 | **Apache-2.0** (weights/code); training data LinTO CC-BY-4.0 attribution | T4 or CPU; GPU int8_float16, CPU int8 | 30.4% WER / 29.5% normalised WER / 12.0% CER on recording-disjoint LinTO held-out test (482 clips, 36.6 min); GPU RTF 0.044 on T4; CPU RTF ~0.889 on 4 threads | Best interim baseline: tiny, fast, permissive, CPU fallback, good reported speed. New model (Oct 2026) and self-reported; benchmark before making default. |
| **TuniSpeech-AI/whisper-tunisian-dialect** | Whisper-large-v2, LoRA merged | 1.54 B; F16 ~3.09 GB | **CC-BY-NC-4.0** (non-commercial) | GPU T4/L4 | Model card reports no metrics; associated corpus reports 24.74% WER / 8.32% CER for Whisper large-v2 on TuniSpeech-21h | Research-only. Do not use in a public service without legal review; report separately in benchmark if used. |
| **oddadmix/Whisperv3-tunisian-codeswitch** | Whisper-large-v3 full fine-tune | 1.54 B; F32 ~6.17 GB | **No licence declared** | GPU | Author reports 17.26% val WER; 15.22% blind NADI 2026 test WER | Technically interesting but **not eligible** without a licence. Exclude from default candidates. |
| **SalahZa/Code_Switched_Tunisian_Speech_Recognition** | Three wav2vec2 streams (FR/EN/TN) + mixer | Multi-model pipeline | Apache-2.0 | GPU; complex inference | 29.47% WER / 12.44% CER on TunSwitch CS | Permissive but more complex to deploy; low priority challenger. |

**Licence bottom line:** default candidates are **LinTO**, **Jais-ASR**, **TheBiggyBang CT2** and **SalahZa** (Apache-2.0). FarukSTT is gated/custom; TuniSpeech is non-commercial; oddadmix has no declared licence. Model licence is not the only legal issue: training-data provenance and required attribution must be documented, and serving the model must comply with its terms.

### C.3 Hardware and deployment expectations

| Deployment | Models | Approximate expectation |
|---|---|---|
| Modal **T4** (16 GB) | TheBiggyBang CT2 int8, LinTO (CPU side), FarukSTT fp16 (if licensed), SalahZa | Cheapest GPU path; good for small Whisper models. No native bf16 on T4 for Jais. |
| Modal **L4** (24 GB) | Jais-ASR bf16, Whisper large-v2/v3, FarukSTT | Better for Jais and large Whisper; ~37% higher GPU list rate than T4, but fewer retries/cold-start waste. |
| CPU (4 threads) | TheBiggyBang CT2 int8; LinTO Vosk; maybe small Whisper | Feasible for small models at ~0.9× realtime or slower; not for Jais. Could be a fallback if Modal is unavailable, but not on Render's 0.1 CPU. |
| Render free | None | 0.1 CPU / 512 MB is not an ASR runtime; only API/MCP/static. |

Memory notes: Jais weights are ~11.4 GB bf16; plan for ≥12 GB VRAM **in addition to** runtime/KV overhead, so a 16 GB T4 is marginal and an L4 24 GB is the sensible target. Whisper large fp16 needs several GB; small CT2 is ~250 MB. Actual peak memory, model load time and cold start must be measured in Phase 4.

### C.4 Reproducible benchmark design

**Corpus**

- Target: 3–5 hours of **legally usable** Tunisian radio audio: station-authorized excerpts, consenting recordings, or public-domain/CC content. Do not use copyrighted broadcasts for evaluation without permission; store only what the permission allows.
- Unit of evaluation: short clips (5–30 s) for accurate WER/CER, plus full recordings for pipeline tests (chunking, timestamps, long-context drift).
- Stratification:
  - Station type: public, private, associative/community.
  - Format: news, interview, call-in, talk, culture, sport, religion, music-heavy.
  - Language: Derja-dominant, MSA-dominant, French/English code-switch, mixed.
  - Acoustics: studio, telephone, field/remote, music/noise, low quality.
  - Speakers: gender, region, age where consented/annotated; no speaker identification claims.
- Ground truth: two fluent Tunisian Arabic transcribers, independent, with a written orthography guide:
  - Derja in Arabic script; French/English words in Latin script where natural; numbers standardised; no diacritics unless needed; hesitations/fillers policy explicit.
  - Adjudicate disagreements; retain raw references and normalized references.
- Metadata: checksum, source/permission, station, date, program, duration, acoustic tags, speaker count (if known), split (dev/test only; test locked).

**Protocol**

- Freeze test set before model runs; no test-set tuning.
- Record model commit/revision, decoding parameters, beam size, VAD, language setting, chunk length, overlap, normalisation, hardware, batch size, seed where applicable.
- Evaluate both raw and normalised text; report WER and CER; raw alone is misleading for Derja spelling variants.
- Report per-stratum and macro/micro averages with 95% confidence intervals (cluster bootstrap over recordings).
- Code-switch WER: WER restricted to tokens annotated as French/English; plus script-consistency error rate.
- Named-entity accuracy: precision/recall/F1 on manually labelled people, organisations, places (exact/fuzzy match after normalisation).
- Robustness: hallucination/insertion rate on music/noise/silence segments; repetition rate; empty/non-speech refusal.
- Timestamps: boundary MAE and coverage for models that emit timestamps; otherwise chunk-level timestamp error.
- Throughput: RTF on T4 and L4; cold-start and model-load time; peak VRAM/RAM; billable seconds per 15-minute radio job.
- Downstream utility: topic and entity extraction F1 on model transcripts vs gold transcripts (does a model with lower WER actually help search?).

**Outputs**

- `docs/asr-benchmark.md` with raw predictions, per-clip scores, CIs, licensing notes, failure examples, and a recommendation.
- Reproducible script/manifest and pinned model revisions; no cherry-picked examples.
- If no model reaches acceptable quality, the platform still ships with human-in-the-loop review and clearly labels transcripts as automatic/assistive. It must not claim verbatim accuracy.

### C.5 Provisional selection strategy

- **Phase 3–4 interim:** TheBiggyBang CT2 on Modal T4, because it is small, fast, Apache-2.0 and suitable for a first end-to-end acceptance test. This is an engineering baseline, not a claim that it is the most accurate.
- **Phase 4 challengers:** Jais-ASR on L4 (if cost per job fits the $30 budget at the approved quota) and LinTO (CPU/T4). If FarukSTT access is obtained and the licence is acceptable for the intended use, include it in a separate benchmark track; otherwise exclude.
- **Decision rule:** choose the permissive model with the best **downstream utility per billable second** on the frozen radio benchmark, not the lowest published WER. Revisit if the licence or cost basis changes.
- **No default LLM dependency.** Summarisation begins extractive/deterministic. Optional self-hosted generative summarisation is evaluated only if it fits free compute and passes factual-consistency checks.

### C.5.1 Addendum — Daytona CPU sandbox check (25 December 2026)

The environment contains a Daytona API key valid for the legacy v0 API and one stopped sandbox named `whisper` in the EU region: 4 vCPU, 8 GB RAM, 10 GB disk, no GPU. A start → harmless command → stop test succeeded. The sandbox contains an unrelated prior `/root/voice` service, FFmpeg, Python 3.10, and a local 1.1 GB LLM.

With the owner's permission, the old LinTO android/Vosk model (267 MB) was removed. Two CPU models were left in a separate test environment; `/root/voice` code and its LLM were not modified:

- `/opt/tuniradio-venv`: `faster-whisper 1.2.1`, `huggingface_hub 2.8.0`, CPU PyTorch and Transformers (needed only for the one-time TuniSpeech conversion).
- `/opt/models/whisper-small-tn-ct2` (239 MB, Apache-2.0).
- `/opt/models/tunispeech-large-v2-ct2` (1.5 GB int8 CTranslate2 conversion; CC-BY-NC-4.0, research/testing only).
- Disk after cleanup: ~4.9 GB free of 10 GB. The sandbox was stopped after testing.

On the 15-second sample bundled with the LinTO model card:

| Engine | Load | Transcribe | RTF (4 CPU threads) | Max RSS | Observation |
|---|---:|---:|---:|---:|---|
| LinTO Vosk/Kaldi (previous, removed) | 0.57 s | 2.55 s | 0.170 | — | Output matched the LinTO model-card example |
| Whisper-small TN CT2 int8 | 0.17 s | 1.85 s | 0.123 | — | Faster, similar content, but misheard “management” as “المنجم” and omitted words; beam/VAD variants did not fix it |
| TuniSpeech large-v2 CT2 int8 | 0.67 s | 7.53 s | 0.502 | 2,345 MB | ~4× slower than small Whisper; also misheard “management” and some French/English terms |

This sample is not radio audio, so it is not a verdict on any model. It does show that **replacing LinTO with a small Apache Whisper model is feasible but not automatically an accuracy upgrade**; TuniSpeech is slower and also not automatically better. The self-reported LinTO held-out result (25.4 WER / 15.7 CER on 400 clips) and the small Whisper result (30.4 WER / 12.0 CER) are mixed rather than a clear win. Real failing radio clips are needed for a meaningful comparison.

Implications:

- **Feasible on the Daytona sandbox:** small Whisper CT2 for fast CPU testing; TuniSpeech large-v2 int8 for slower research tests (non-commercial licence); FFmpeg experiments; short clips.
- **Not feasible on the Daytona sandbox:** Jais-ASR (5.7 B, ~11.4 GB weights, ≥12 GB VRAM), practical FarukSTT (6.17 GB F32, gated custom licence, conversion needs more free disk/RAM), and GPU-class throughput.
- **Best accuracy path:** benchmark Jais-ASR on a Modal L4 against the approved radio test set; keep Daytona as an optional CPU benchmark/dev sandbox rather than the production worker.

### C.6 Speaker diarization

Diarization is optional and out of the critical path. If added later:

- Separate "who spoke when" (anonymous `SPEAKER_1`, `SPEAKER_2`) from "who is this person" (identity resolution).
- Use an open, licence-compatible diarization model only after benchmark; record diarization model run separately.
- Never infer a real identity from voice alone. Link a speaker label to a person only through explicit metadata, a verified guest list, or human review.
- Diarization errors must not break transcript search; segments remain usable with `speaker_label=null`.

---

## D. Database design

### D.1 Design principles

- PostgreSQL is the relational source of truth. No graph database in v1; relationships are relational edges with evidence.
- UUID primary keys (application-generated UUIDv7 or equivalent time-sortable UUID) for stable API IDs; human-readable unique slugs for stations/topics.
- `country_code` and region hierarchy are general, not Tunisia-only.
- Append-only provenance for station facts and recommendations; canonical records are projections of verified claims.
- Separate **origin** (source-reported, verified, auto-extracted, AI-generated, inferred) from **verification status** (unverified, verified, disputed, rejected).
- Keep AI-derived output in separate tables/rows from transcripts; never overwrite a transcript with a summary.
- Use `timestamptz` UTC; store display timezone separately where needed.
- Use check constraints/enums for controlled vocabularies; taxonomy tables for expandable topics.
- Soft delete only where retention/audit requires it; user-requested deletion must actually delete object and personal data as policy requires.

### D.2 Core ERD

```mermaid
erDiagram
    USERS ||--o{ API_TOKENS : owns
    USERS ||--o{ AUDIO_FILES : uploads
    USERS ||--o{ PROCESSING_JOBS : requests
    USERS ||--o{ AUDIT_LOGS : performs

    DATA_SOURCES ||--o{ STATION_FIELD_CLAIMS : supports
    STATIONS ||--o{ STATION_FIELD_CLAIMS : has
    STATIONS ||--o{ STATION_ALIASES : known_as
    STATIONS ||--o{ STATION_REGIONS : covers
    REGIONS ||--o{ STATION_REGIONS : includes
    STATIONS ||--o{ STATION_LANGUAGES : uses
    STATIONS ||--o{ STATION_ORGANIZATIONS : affiliated_with
    ENTITIES ||--o{ STATION_ORGANIZATIONS : organization
    STATIONS ||--o{ AUDIO_FILES : receives
    STATIONS ||--o{ BROADCASTS : broadcasts
    AUDIO_FILES ||--o{ BROADCASTS : underlies
    BROADCASTS ||--o{ PROCESSING_JOBS : processed_by
    PROCESSING_JOBS ||--o{ JOB_EVENTS : logs
    PROCESSING_JOBS ||--o{ MODEL_RUNS : executes
    BROADCASTS ||--o{ TRANSCRIPTS : has
    MODEL_RUNS ||--o{ TRANSCRIPTS : produces
    TRANSCRIPTS ||--o{ TRANSCRIPT_SEGMENTS : contains
    TRANSCRIPT_SEGMENTS ||--o{ ENTITY_MENTIONS : locates
    BROADCASTS ||--o{ ENTITY_MENTIONS : mentions
    ENTITIES |o--o{ ENTITY_MENTIONS : resolved_to
    BROADCASTS ||--o{ BROADCAST_TOPICS : classified_as
    TOPICS ||--o{ BROADCAST_TOPICS : applied_to
    BROADCASTS ||--o{ BROADCAST_KEYWORDS : has
    BROADCASTS ||--o{ BROADCAST_SUMMARIES : summarized_by
    BROADCASTS ||--o{ BROADCAST_LANGUAGES : language_mix
    BROADCASTS ||--o{ BROADCAST_PARTICIPANTS : includes
    PEOPLE ||--o{ BROADCAST_PARTICIPANTS : person
    ENTITIES ||--o| PEOPLE : person_profile
    ENTITIES ||--o| ORGANIZATIONS : organization_profile
    ENTITIES ||--o| LOCATIONS : location_profile
    ENTITIES ||--o{ ENTITY_ALIASES : known_as
    ENTITIES ||--o{ ENTITY_RELATIONSHIPS : source
    ENTITIES ||--o{ ENTITY_RELATIONSHIPS : target
    PEOPLE ||--o{ PERSON_EXPERTISE : expertise
    STATIONS ||--o{ COLLABORATION_RECOMMENDATIONS : source_station
    COLLABORATION_RECOMMENDATIONS ||--o{ RECOMMENDATION_EVIDENCE : supported_by
    STATIONS ||--o{ COLLABORATIONS : involved_in
    ENTITIES ||--o{ COLLABORATIONS : partner
    RECOMMENDATION_EVIDENCE ||--o| BROADCASTS : evidence_broadcast
    RECOMMENDATION_EVIDENCE ||--o| TRANSCRIPT_SEGMENTS : evidence_segment
```

The ERD is intentionally high-level; `DATA_SOURCES` also supports entity relationships, collaborations and other evidence links via nullable FKs. `USAGE_COUNTERS`, `PROVIDER_QUOTA_SNAPSHOTS` and `SYSTEM_SETTINGS` are operational tables not shown.

### D.3 Proposed tables

The schema is deliberately wider than the first release. It is migrated in slices, not created all at once: Phase 1 uses identity/operations; Phase 2 adds the registry; Phase 3 adds audio/broadcasts/jobs; Phase 4 adds transcripts/model runs; Phase 5 adds topics/entities/summaries/search; Phase 6 adds collaboration tables. This keeps v1 small without painting later phases into a corner.

#### Identity, access and operations

| Table | Purpose | Key columns / constraints |
|---|---|---|
| `users` | Local accounts | `id`, `email` unique (citext/lower), `password_hash` (Argon2id), `display_name`, `role` (`admin`/`researcher`/`user`), `is_active`, `created_at`, `last_login_at` |
| `api_tokens` | Machine/API/MCP tokens | `id`, `user_id`, `token_prefix` (display), `token_hash` unique, `name`, `scopes` text[], `expires_at`, `revoked_at`, `last_used_at`, `created_at`; never store raw token |
| `audit_logs` | Security/admin audit | `id`, `actor_user_id` nullable, `action`, `resource_type`, `resource_id`, `ip_hash`, `metadata` JSONB (no secrets/transcript content), `created_at` |
| `usage_counters` | App-level quota accounting | `id`, `scope` (`user`/`global`/`provider`), `subject_id` nullable, `period_start`, `period_end`, `metric` (`jobs`, `audio_seconds`, `bytes_uploaded`, `gpu_seconds_est`, `bytes_stored`), `value`; unique `(scope, subject_id, period_start, metric)`; increment transactionally at job creation |
| `provider_quota_snapshots` | Observed provider quota state | `id`, `provider`, `period_start`, `period_end`, `metric`, `used`, `limit`, `source` (`manual`/`api`), `observed_at`, `notes`; used for dashboards and fail-safe gating |
| `system_settings` | Admin-configurable limits | `key` PK, `value` JSONB, `updated_by`, `updated_at`; e.g. `max_duration_seconds`, `daily_job_limit`, `enabled_asr_models` |
| `data_sources` | Provenance registry | `id`, `name`, `source_type` (`regulator`/`broadcaster`/`station_site`/`directory`/`research`/`press`/`manual`), `url`, `country_codes` text[], `categories` text[], `access_method`, `license_terms`, `robots_notes`, `reliability_notes`, `last_checked_at`, `is_active`, timestamps |

#### Station registry

| Table | Purpose | Key columns / constraints |
|---|---|---|
| `regions` | Hierarchical geography | `id`, `country_code`, `code`, `name`, `level` (`country`/`governorate`/`delegation`/`municipality`), `parent_id` nullable; unique `(country_code, code)` |
| `stations` | Canonical station record | `id`, `slug` unique, `name`, `name_ar`, `name_fr`, `station_type` (`public`/`private`/`associative`/`community`/`online`/`other`), `country_code`, `website_url`, `description`, `headquarters`, `status` (`active`/`inactive`/`unknown`), `first_seen_at`, `last_verified_at`, timestamps; no fabricated defaults |
| `station_aliases` | Alternate names/transliterations | `id`, `station_id`, `alias`, `language_code`, `alias_type`, `source_id`; unique `(station_id, alias, language_code)` |
| `station_field_claims` | Per-field provenance and history | `id`, `station_id`, `field_name`, `value` JSONB, `source_id`, `source_url`, `origin` (`verified`/`source_reported`/`inferred`/`unavailable`), `verification_status` (`unverified`/`verified`/`disputed`/`rejected`), `confidence` numeric nullable, `valid_from`, `valid_to`, `checked_at`, `created_by`; index `(station_id, field_name, valid_to)`; append/history, not destructive overwrite |
| `station_regions` | Coverage/headquarters regions | `station_id`, `region_id`, `coverage_type` (`headquarters`/`broadcast`/`editorial`/`served`), `source_id` nullable, `status`; PK composite |
| `station_languages` | Broadcasting languages | `station_id`, `language_code`, `usage_role` (`primary`/`secondary`), `source_id` nullable; PK composite |
| `station_organizations` | Ownership/operator/license holder | `id`, `station_id`, `organization_id` FK `entities`, `relationship_type` (`owner`/`operator`/`license_holder`/`affiliate`), `ownership_pct` nullable, `valid_from`, `valid_to`, `source_id`, `verification_status`; do not infer ownership from a mention |

#### Audio, broadcasts and jobs

| Table | Purpose | Key columns / constraints |
|---|---|---|
| `audio_files` | Original uploaded audio metadata (object in storage) | `id`, `owner_user_id`, `station_id` nullable, `storage_bucket`, `storage_key` unique, `original_filename`, `mime_type`, `format`, `size_bytes`, `sha256`, `duration_ms` nullable, `sample_rate` nullable, `channels` nullable, `source_type` (`upload`/`browser_recording`), `rights_attested` boolean, `rights_notes`, `retention_until`, `status` (`awaiting_upload`/`uploaded`/`validated`/`rejected`/`quarantined`/`deleted`), `uploaded_at`, `validated_at`, timestamps; index `(owner_user_id, created_at)`, `(status, retention_until)` |
| `broadcasts` | Editorial record for a recording | `id`, `station_id`, `audio_file_id`, `title`, `description`, `broadcast_date`, `broadcast_time`, `timezone`, `source_note`, `format`, `content_category`, `visibility` (`private`/`internal`/`public`), `created_by`, timestamps; index `(station_id, broadcast_date)`, `(visibility, broadcast_date)` |
| `processing_jobs` | Durable job queue and lifecycle | `id`, `job_type`, `audio_file_id`, `broadcast_id` nullable, `requested_by`, `idempotency_key`, `options` JSONB, `status`, `progress_pct`, `attempts`, `max_attempts`, `next_attempt_at`, `blocked_reason`, `locked_by`, `locked_at`, `lease_expires_at`, `last_heartbeat_at`, `cancel_requested_at`, `started_at`, `completed_at`, `error_code`, `error_message`, `failure_class` (`transient`/`permanent`), timestamps; unique `(requested_by, idempotency_key)`; partial index `(status, next_attempt_at) WHERE status IN ('QUEUED','PROCESSING')`; index `lease_expires_at` |
| `job_events` | Append-only state history | `id`, `job_id`, `from_status`, `to_status`, `attempt`, `message`, `metadata` JSONB, `created_at`; index `(job_id, created_at)` |
| `model_runs` | One execution of a model/stage | `id`, `job_id`, `stage` (`asr`/`analysis`/`diarization`), `provider`, `model_name`, `model_version`, `model_revision`, `config` JSONB, `started_at`, `finished_at`, `processing_ms`, `gpu_type`, `billable_seconds`, `estimated_cost_usd`, `status`, `error_message`; unique `(job_id, stage, attempt)` where applicable |

#### Transcripts and deterministic/AI analysis

| Table | Purpose | Key columns / constraints |
|---|---|---|
| `transcripts` | One transcript per processing run | `id`, `broadcast_id`, `job_id`, `model_run_id`, `language_code` nullable, `is_primary` boolean, `superseded_by_id` nullable self-FK, `full_text`, `word_count`, `duration_ms`, `avg_confidence` nullable, `created_at`; unique `(broadcast_id, job_id)`; partial unique index one primary per broadcast where `is_primary AND superseded_by_id IS NULL` |
| `transcript_segments` | Timestamped segments and search vector | `id`, `transcript_id`, `seq`, `start_ms`, `end_ms`, `text`, `normalized_text`, `speaker_label` nullable, `language_code` nullable, `confidence` nullable, `words` JSONB nullable, `search_vector` tsvector generated, `timestamp_source` (`model`/`chunk`/`manual`); unique `(transcript_id, seq)`; index `(transcript_id, start_ms)`; GIN `search_vector` |
| `broadcast_languages` | Estimated language distribution | `broadcast_id`, `language_code`, `share` numeric, `method`, `model_run_id` nullable; PK `(broadcast_id, language_code, method)`; label as estimated |
| `topics` | Expandable taxonomy | `id`, `parent_id` nullable, `slug` unique, `name_en`, `name_ar`, `name_fr` nullable, `description`, `keywords` JSONB (multilingual), `taxonomy_version`, `is_active`; index `(parent_id)` |
| `broadcast_topics` | Topic assignments | `id`, `broadcast_id`, `topic_id`, `score`, `method` (`keyword`/`model`/`manual`), `model_run_id` nullable, `verification_status`, `evidence_segment_ids` uuid[] nullable; unique `(broadcast_id, topic_id, model_run_id)`; index `(topic_id, score)` |
| `broadcast_keywords` | Important terms | `id`, `broadcast_id`, `keyword`, `normalized_keyword`, `score`, `method`, `model_run_id` nullable; unique `(broadcast_id, normalized_keyword, model_run_id)` |
| `broadcast_summaries` | Summary outputs (separate from transcript) | `id`, `broadcast_id`, `summary_type` (`short`/`detailed`/`key_points`), `language_code`, `content` JSONB (text or list of points with segment refs), `method` (`extractive`/`model`), `model_run_id` nullable, `is_ai_generated` boolean, `verification_status`, `generated_at`; never overwrite transcript |

#### Entities, graph and expertise

| Table | Purpose | Key columns / constraints |
|---|---|---|
| `entities` | Supertype for people, organisations, locations, events and brands | `id`, `entity_type` (`person`/`organization`/`location`/`event`/`brand`/`other`), `canonical_name`, `name_ar`, `name_fr` nullable, `country_code` nullable, `website_url`, `description`, `verification_status`, `merged_into_id` nullable, `created_at`, `updated_at`; index `entity_type`, `country_code`; self-FK `merged_into_id`; government/company/university/NGO/public institution are `organizations.org_type` values |
| `entity_aliases` | Alternate names/transliterations | `id`, `entity_id`, `alias`, `language_code`, `alias_type`, `source_id` nullable; index trigram on `alias` |
| `people` | Person subtype | `entity_id` PK/FK, `given_name`, `family_name`, `public_role`, `field`, `profile_url` |
| `organizations` | Organisation subtype | `entity_id` PK/FK, `org_type` (`government`/`company`/`university`/`ngo`/`media`/`incubator`/`other`), `legal_name`, `website_url`, `country_code` |
| `locations` | Location subtype | `entity_id` PK/FK, `country_code`, `region_id` nullable, `latitude`, `longitude` |
| `entity_mentions` | Evidence of a mention in a segment | `id`, `entity_id` nullable (unresolved mentions allowed), `broadcast_id`, `transcript_segment_id`, `surface_text`, `start_char`, `end_char`, `mention_type` (`incidental`/`participant`/`self_identified`/`other`), `extraction_method`, `confidence`, `model_run_id` nullable, `verification_status`; index `(entity_id)`, `(broadcast_id)`, `(transcript_segment_id)` |
| `broadcast_participants` | People who took part (not incidental mentions) | `id`, `broadcast_id`, `person_id` FK `people`, `role` (`host`/`presenter`/`guest`/`interviewee`/`expert`/`other`), `evidence_segment_id` nullable, `source_id` nullable, `verification_status`, `confidence`, `model_run_id` nullable; unique `(broadcast_id, person_id, role)` |
| `entity_relationships` | Evidence-backed edges | `id`, `source_entity_id`, `target_entity_id`, `relationship_type`, `evidence_broadcast_id` nullable, `evidence_segment_id` nullable, `source_id` nullable, `description`, `valid_from`, `valid_to`, `confidence` nullable, `verification_status`, `model_run_id` nullable; index both endpoints and type; no unique constraint (multiple evidence rows) |
| `person_expertise` | Expertise, not mere mention | `id`, `person_id` FK `people`, `topic_id` nullable, `keyword` nullable, `evidence_segment_id` nullable, `source_id` nullable, `verification_status`, `confidence`; require at least one of topic/keyword; only populated from interviews/profile evidence |

#### Collaboration and recommendations

| Table | Purpose | Key columns / constraints |
|---|---|---|
| `collaboration_recommendations` | Suggestions, never confirmed partnerships | `id`, `recommendation_type` (`station_org`/`station_station`/`expert_station`/`brand_station`), `source_station_id` nullable, `target_station_id` nullable, `target_entity_id` nullable, `title`, `score` numeric, `score_breakdown` JSONB, `rationale`, `algorithm_version`, `status` (`suggested`/`reviewed`/`dismissed`/`accepted`), `generated_at`, `expires_at`, `reviewed_by`, `reviewed_at`; check target shape per type in service + DB check where feasible |
| `recommendation_evidence` | Why a recommendation exists | `id`, `recommendation_id`, `broadcast_id` nullable, `transcript_segment_id` nullable, `entity_id` nullable, `evidence_type`, `weight`, `note`; index `(recommendation_id)` |
| `collaborations` | Recorded/confirmed collaborations or programmes | `id`, `collaboration_type`, `station_id`, `partner_station_id` nullable, `partner_entity_id` nullable, `title`, `description`, `status` (`proposed`/`active`/`completed`/`cancelled`), `started_at`, `ended_at`, `source_id` nullable, `evidence_url`, `verification_status`, `created_by`, `created_at`; distinct from recommendations |

### D.4 Key relationships and constraints

- A **station** has many **claims**, not one mutable blob. `station_field_claims` records what each source says; a projection chooses the current verified value. Conflicts remain visible (`disputed`).
- A **station** can have multiple broadcasts and multiple audio files. An audio file may in principle back more than one broadcast (e.g., a long recording split editorially), so `broadcasts.audio_file_id` is indexed but not unique.
- A **broadcast** can have multiple transcripts (different models/reruns). Only one is primary; older transcripts remain for comparison.
- A **transcript** has ordered segments; `transcript_segments` cascade on transcript deletion (retention policy). Search vector is generated from normalized text.
- An **entity mention** always belongs to a broadcast/segment; `entity_id` may be null until resolved. This avoids inventing an entity for an ambiguous name.
- **Incidental mentions** are not participants and not experts. Expertise requires interview/guest evidence or a public professional source.
- **Recommendations** and **collaborations** are separate tables. Accepting a recommendation does not create a confirmed collaboration; an admin/researcher must create a `collaborations` record with evidence.
- All evidence FKs are nullable where evidence may come from a public source or a transcript segment; services enforce that at least one evidence link exists for non-manual claims.

### D.5 Indexing and search strategy

| Need | Index / technique |
|---|---|
| Station lookup/filter | B-tree on `stations(country_code, station_type, status)`, unique `slug`; trigram GIN on `stations.name`, `station_aliases.alias` |
| Station claim history | B-tree `(station_id, field_name, valid_to)`; partial index current rows `WHERE valid_to IS NULL` |
| Broadcast browsing | B-tree `(station_id, broadcast_date DESC)`, `(visibility, broadcast_date DESC)` |
| Job claiming | Partial B-tree `(status, next_attempt_at) WHERE status IN ('QUEUED','PROCESSING')`; index `lease_expires_at` |
| Transcript retrieval | Unique `(transcript_id, seq)`; B-tree `(transcript_id, start_ms)` |
| Full-text search | `transcript_segments.search_vector` `tsvector` generated from normalized text; **GIN** index; query with `websearch_to_tsquery`/`plainto_tsquery` and `ts_rank_cd` |
| Fuzzy name search | `pg_trgm` GIN on station/entity/alias names; `similarity` ranking |
| Entity/mention lookup | B-tree `entity_mentions(entity_id)`, `(broadcast_id)`, `(transcript_segment_id)` |
| Topic analytics | B-tree `broadcast_topics(topic_id, score)`, join to broadcasts/date; aggregate queries |
| Recommendation evidence | B-tree `recommendation_evidence(recommendation_id)` |
| Retention cleanup | B-tree `audio_files(status, retention_until)` |

**Search design:**

- Start with **PostgreSQL full-text search + `pg_trgm`**. Search across segments, broadcasts, topics, entities and stations with filters.
- For Arabic/Derja, normalise before indexing/querying (alef/hamza forms, tatweel/diacritics, optional ta marbuta handling; keep display text untouched). Use `simple` tokenisation for the mixed-language vector; benchmark PostgreSQL's `arabic` Snowball configuration as an additional vector for MSA, not as the only index.
- For French, use `unaccent` and lowercase; for English, lowercase; preserve Latin-script tokens from code-switching.
- `pg_trgm` is a fuzzy aid for names and spelling variants, not a replacement for token search.
- **Vector/semantic search is not first-version.** Add only after a search evaluation shows FTS misses meaningful paraphrases. If justified, add embeddings in a separate table behind a feature flag, with model/version and re-embedding policy. Neon supports `pg_trgm` and makes `pgvector` available on all plans, so no new database provider would be needed. Do not add vector search speculatively.
- **Known limitation:** Arabizi (Latin-script Derja) is not reliably handled by Arabic-script FTS; later transliteration/query expansion can be evaluated.

### D.6 Provenance and trust model

| Dimension | Allowed values | Where stored |
|---|---|---|
| Origin | `verified`, `source_reported`, `auto_extracted`, `ai_generated`, `inferred`, `unavailable` | `station_field_claims.origin`, analysis tables, recommendation/evidence |
| Verification | `unverified`, `verified`, `disputed`, `rejected` | claims, mentions, relationships, collaborations |
| Method | `manual`, `keyword-v1`, `extractive-v1`, `asr:<model>@<rev>`, etc. | `method`, `model_runs` |
| Evidence | source URL, source ID, broadcast ID, transcript segment ID, quoted span | `data_sources`, claims, mentions, `recommendation_evidence` |
| Confidence | numeric where meaningful; otherwise null | claims/mentions; never fake precision |
| Time | `retrieved_at`, `checked_at`, `valid_from/to`, `generated_at` | all provenance rows |

UI labels must distinguish: **Verified**, **Source-reported**, **Auto-extracted**, **AI-generated**, **Suggested**. A summary shown in the UI must carry its label and link to the transcript; a recommendation must show “suggestion, not a confirmed partnership”.

### D.7 Retention, history and privacy

- Original audio: `retention_until`, default 30 days for the pilot; owner/admin deletion; cleanup job deletes object and marks `audio_files.deleted`, removes object metadata, keeps an audit tombstone.
- Transcripts/analysis: retained unless broadcast/audio deletion policy requires removal; user-requested deletion cascades to transcript segments and derived analysis where legally required.
- Station metadata: append-only claim history preserves source changes; current value projected.
- Audit log: no raw passwords/tokens, no transcript content, no full IP addresses (store salted hash), configurable retention.
- No public exposure by default. `visibility` controls broadcast/transcript access; station registry is public. Public sharing is an explicit action.

### D.8 Data collection and station registry methodology

Published counts of Tunisian radio stations differ because of licensing status, inactivity, web-only stations and different dates. For example, ONT's presentation lists 12 public, 17 private and 20 associative radios, while a 2024 Internews assessment reports different associative/web counts and HAICA's directory pages are partly older. TuniRadio must therefore **not** publish a single “official total” without reconciliation. The registry stores each station with status, source claims and dates.

| Source | Type | Intended use | Access/legal notes |
|---|---|---|---|
| HAICA — public/private/associative radio pages and media directory | Regulator | Licensing category, official names, establishment, coverage, contact data where published | Public web pages; check robots/terms; manual/curated; cite page and retrieved date; category pages may be outdated |
| Office National de la Télédiffusion (ONT) — radio pages | Public transmission operator | Public/private/associative lists, FM frequencies, coverage descriptions | Public web pages; technical coverage is source-reported; verify current page state |
| Établissement de la Radio Tunisienne (ERT) / official station sites | Public broadcaster | Public national/regional stations, official descriptions, websites, streams | Use official site metadata; do not capture/redistribute streams; respect terms |
| Individual station official websites and contact pages | Primary station source | Description, programmes, languages, contacts, social links, ownership statements | Respect robots/ToS; no protected scraping; record URL and date |
| Media Ownership Monitor Tunisia, Internews media landscape, reputable press | Secondary/research | Ownership, structural context, changes (e.g., station transfers), discovery leads | Secondary; require corroboration before marking verified; note publication date |
| Independent directories (e.g., Tounesna, radio directories) | Discovery only | Find stations/streams/frequencies to verify elsewhere | Not authoritative; do not copy unverified counts; check terms |

**Registry workflow:** discover → create draft station with source → collect each field as a claim → reconcile against primary source → mark verified/source-reported/inferred/unavailable → record `last_verified_at` → periodic re-check. Missing fields remain null/unavailable; never fill with guesses. Ownership is recorded only with a public source or official statement. Web-only stations are typed `online`/`other` when no broadcast licence is evidenced, not silently mixed with licensed FM stations.

---

## E. Flask and MCP architecture

### E.1 Proposed repository structure

```text
tuniradio/
├── backend/
│   ├── app/
│   │   ├── __init__.py            # create_app()
│   │   ├── asgi.py                # Starlette host: /mcp + Flask WSGI
│   │   ├── config.py
│   │   ├── extensions.py          # db, migrate, login, limiter, csrf
│   │   ├── errors.py
│   │   ├── logging.py
│   │   ├── api/                   # Flask blueprints
│   │   │   ├── auth.py
│   │   │   ├── stations.py
│   │   │   ├── audio.py
│   │   │   ├── jobs.py
│   │   │   ├── broadcasts.py
│   │   │   ├── search.py
│   │   │   ├── topics.py
│   │   │   ├── entities.py
│   │   │   ├── analytics.py
│   │   │   ├── collaborations.py
│   │   │   └── admin.py
│   │   ├── models/                # SQLAlchemy 2 declarative models
│   │   ├── schemas/               # Pydantic v2 models shared by API and MCP
│   │   ├── services/              # framework-agnostic business logic
│   │   ├── repositories/          # query helpers, locking, pagination
│   │   ├── integrations/          # object storage, Modal client, ASR contract
│   │   ├── mcp/                   # MCP server, tools, resources, auth
│   │   └── static/                # built React assets (CI artifact)
│   ├── workers/
│   │   ├── modal_app.py           # Modal app, trigger, sweeper, GPU function
│   │   └── pipeline/              # probe, normalise, chunk, ASR adapters, analysis
│   ├── migrations/                # Alembic
│   ├── tests/
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── services/
│   │   ├── hooks/
│   │   ├── types/
│   │   └── layouts/
│   └── package.json
├── infrastructure/                # deploy notes, render.yaml, modal config examples
├── docs/
├── scripts/
├── .env.example
├── .gitignore
└── README.md
```

### E.2 Flask application factory and layers

- `create_app(config_name)` loads configuration from environment, initialises extensions, registers blueprints, error handlers, security headers and static SPA fallback.
- **Blueprints** stay thin: parse/validate with Pydantic, call a service, return the standard envelope. No SQL or model calls in route handlers.
- **Services** are framework-agnostic Python classes/functions. They accept a SQLAlchemy `Session`/Unit of Work explicitly. This lets Modal and MCP use them without Flask request context.
- **Repositories** exist for nontrivial queries (search, job claim, entity graph, recommendations), not as empty wrappers around every model.
- **Database**: SQLAlchemy 2.0 + Alembic (Flask-Migrate optional; Alembic directly is clearer for worker/MCP sharing). `psycopg` 3. Pool size small (e.g., 2–3) because one backend and one worker; use Neon pooled connection string.
- **Validation**: Pydantic v2 schemas for request/response, shared with MCP tool input models where possible. A small Flask decorator validates JSON and converts `ValidationError` to the standard error envelope.
- **Auth**: server-side session cookie for the SPA (Flask-Login), CSRF token for state-changing cookie requests; bearer API tokens for API clients/MCP. No JWT issuance needed in v1.
- **Rate limiting**: Flask-Limiter with in-memory storage for the single Render process, plus durable per-user/global counters in Postgres for quotas and duplicate control. If the process restarts, in-memory rapid-abuse limits reset; durable quotas do not.
- **Logging**: structured JSON logs with request ID/job ID; redact credentials, tokens, email addresses and transcript content. Job lifecycle is also in `job_events`.
- **Error handling**: central mapping from domain errors (`NotFound`, `Forbidden`, `ValidationError`, `QuotaExceeded`, `Conflict`, `ProviderUnavailable`) to stable JSON. Unexpected errors get a request ID and generic message; no stack traces to clients.

### E.3 API conventions

Base path: `/api/v1`.

Success:

```json
{"data": {"...": "..."}, "meta": {"request_id": "..."}}
```

Error:

```json
{
  "error": {
    "code": "quota_exceeded",
    "message": "Daily processing capacity is temporarily exhausted.",
    "details": {"retry_after_seconds": 3600},
    "request_id": "..."
  }
}
```

- Dates/times ISO 8601 UTC; durations in seconds (API) or milliseconds (transcript segments, documented explicitly).
- Pagination: `limit` + `offset` for simple admin lists; cursor (`after`) for jobs/broadcasts/search where stable ordering matters. Responses include `next_cursor`.
- Idempotency: `Idempotency-Key` header required on `POST /jobs` and optional on upload ticket creation.
- Auth: `Authorization: Bearer <token>` for API/MCP; browser session cookie + CSRF for SPA. 401/403 consistent.
- Rate/quotas: `429` for per-user rate limit, `503` with `retry_after_seconds` for provider/global quota unavailability; never a silent paid fallback.
- Visibility: public station registry; broadcasts private by default. Unauthorised access returns 404 for private resources to avoid existence leaks, or 403 where the resource is known; choose one policy and test it.

### E.4 Proposed routes

| Blueprint | Method + path | Access | Purpose |
|---|---|---|---|
| Auth | `POST /auth/register` | Invite/admin-controlled (disabled by default) | Create account; no open public registration in pilot |
| Auth | `POST /auth/login`, `POST /auth/logout`, `GET /auth/me` | Public/session | Session lifecycle |
| Auth | `GET/POST /api-tokens`, `DELETE /api-tokens/{id}` | Authenticated | Create/list/revoke personal tokens; raw token shown once |
| Stations | `GET /stations`, `GET /stations/{slug_or_id}` | Public | Search/filter/profile with claims/sources |
| Stations | `POST /stations`, `PATCH /stations/{id}`, `POST /stations/{id}/claims` | Researcher/admin | Curated registry maintenance |
| Sources | `GET /sources`, `POST /sources`, `PATCH /sources/{id}` | Public read; admin write | Data-source registry |
| Audio | `POST /audio/uploads` | User+ | Validate request/limits; create audio row; return presigned PUT |
| Audio | `POST /audio/{id}/complete`, `GET /audio/{id}`, `DELETE /audio/{id}` | Owner/admin | Finalise, inspect, delete subject to policy |
| Audio | `GET /audio/{id}/download-url` | Owner/researcher/admin | Short-lived presigned GET for playback |
| Jobs | `POST /jobs` | User+ | Create processing job with Idempotency-Key; returns 202 |
| Jobs | `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/cancel`, `POST /jobs/{id}/retry` | Owner/admin | Status, list, cancel, retry |
| Broadcasts | `GET /broadcasts`, `GET /broadcasts/{id}`, `PATCH /broadcasts/{id}` | Visibility-based | Browse, view, edit metadata |
| Transcripts | `GET /broadcasts/{id}/transcript`, `GET /broadcasts/{id}/transcript/segments` | Visibility-based | Transcript + timestamped segments |
| Analysis | `GET /broadcasts/{id}/analysis` | Visibility-based | Topics, keywords, language mix, entities, summaries with provenance |
| Search | `GET /search?q=&type=&station_id=&topic=&from=&to=&cursor=&limit=` | Visibility-based | Full-text/trigram search across allowed content |
| Topics | `GET /topics`, `GET /topics/{slug}` | Public | Taxonomy and aggregate counts |
| Entities | `GET /entities`, `GET /entities/{id}` | Public/visibility | Entity profile, mentions, relationships, expertise with status |
| Analytics | `GET /analytics/overview`, `/analytics/topics`, `/analytics/trends`, `/analytics/coverage`, `/analytics/usage` | Public for aggregate published data; admin for usage | No fabricated metrics; empty states |
| Collaborations | `GET /recommendations`, `POST /recommendations/generate`, `PATCH /recommendations/{id}` | Researcher/admin (generate/review), read as configured | Rule-based suggestions + review status |
| Collaborations | `GET /collaborations`, `POST /collaborations` | Public read; admin write | Confirmed/recorded collaborations |
| Admin | `GET/PATCH /admin/settings`, `GET /admin/usage`, `GET /admin/quota-status` | Admin | Limits, quotas, provider snapshots |
| Health | `GET /healthz`, `GET /readyz` | Public | Liveness/readiness (no secrets) |
| MCP | `/mcp` | Bearer token | Streamable HTTP MCP endpoint |

### E.5 Roles and permissions

| Capability | User | Researcher | Admin |
|---|---|---|---|
| Browse public registry/search public broadcasts | Yes | Yes | Yes |
| Submit audio / create own jobs | Yes (within quota) | Yes | Yes |
| View own private jobs/audio | Yes | Yes | Yes |
| Edit station claims / sources | No | Yes (with audit) | Yes |
| Publish broadcast/transcript | No | Optional (approval workflow) | Yes |
| Review recommendations | No | Yes | Yes |
| Create confirmed collaboration | No | No | Yes |
| Manage users, roles, quota settings, provider sources | No | No | Yes |

MCP token scopes are a subset of the owning user's permissions: `stations:read`, `broadcasts:read`, `broadcasts:write` (upload/submit only if user role allows), `analysis:read`, `entities:read`, `collaborations:read`, `recommendations:write` (researcher/admin), `admin:read`. Token verification loads the user, checks active status/scopes, and rejects cross-user access.

### E.6 MCP architecture

- Use the official **MCP Python SDK v2** (`mcp.server.MCPServer`), which returns a Starlette ASGI app via `streamable_http_app()`. Mount it at `/mcp`; the host Starlette app must run `mcp.session_manager.run()` in its lifespan.
- MCP tools call the **same service layer** as Flask. No HTTP loopback to Flask, no duplicate search/SQL, no separate worker.
- Tool functions use Pydantic models for inputs/outputs. All errors become structured MCP `CallToolResult` errors with `code`, `message`, `retryable` and `request_id`.
- Long-running audio submission returns **immediately** with a job ID. No MCP tool waits for ASR. `get_processing_status` returns `retry_after_seconds`.
- Audio bytes are not sent through MCP in normal operation. `create_audio_upload` returns a short-lived presigned URL + headers; after upload `submit_audio_for_analysis` verifies the object via HEAD and enqueues.
- Resources are read-only views for station profiles, broadcast records, topic taxonomy, entity profiles, confirmed collaborations and recommendations (with status). Resources apply the same visibility rules as the API.
- **Auth v1:** hashed personal API tokens as bearer tokens, verified via the SDK `TokenVerifier`/custom Starlette middleware; scopes in `api_tokens`. MCP authorization is optional in the current spec, and a static bearer token is a permitted deployment pattern for headless agents, though not the spec's OAuth flow. Document this clearly for clients.
- **OAuth upgrade path:** if third-party browser-based clients need per-user consent, enable Neon Managed Better Auth's OAuth Provider plugin (beta) for the MCP resource and verify its tokens; this keeps the identity provider inside the existing Neon project. Do not build a custom OAuth server in Phase 7 unless required.

### E.7 Initial MCP tools

All tools are read-only unless marked write; all outputs include provenance/verification and a `meta.request_id`. “User+” means token owner's role must permit it.

| Tool | Input (typed, validated) | Output (structured) | Scope / mode |
|---|---|---|---|
| `search_radio_stations` | `query?`, `station_type?`, `region_code?`, `language?`, `status?`, `limit≤50`, `cursor?` | Matching stations, summary fields, evidence status, pagination | `stations:read`, sync |
| `get_station_profile` | `station_id` or `slug`, `include_claims?` | Canonical profile, language/region, claims grouped by verification, sources, broadcast counts | `stations:read`, sync |
| `compare_radio_stations` | `station_ids[2..5]`, `dimensions?` | Side-by-side fields; missing values `null`/`unavailable`; no fabricated ranking | `stations:read`, sync |
| `create_audio_upload` | `filename`, `content_type`, `size_bytes`, `sha256?`, `station_id`, optional broadcast metadata | `audio_id`, upload URL, required headers, `expires_at` | `broadcasts:write`, sync |
| `submit_audio_for_analysis` | `audio_id`, `station_id`, `title?`, `description?`, `broadcast_date?`, `broadcast_time?`, `options?`, `idempotency_key?` | `job_id`, `status=QUEUED`, `poll_after_seconds`, links | `broadcasts:write`, async pattern (returns immediately) |
| `get_processing_status` | `job_id` | Status, progress, `blocked_reason?`, error, broadcast/transcript IDs, `retry_after_seconds` | `broadcasts:read` (owner/admin), sync |
| `get_broadcast_transcript` | `broadcast_id`, `cursor?`, `limit≤100`, `max_chars?` | Transcript metadata + paginated timestamped segments, language, model run | `broadcasts:read`, sync |
| `get_broadcast_summary` | `broadcast_id` | Short/detailed/key points with method, label, evidence segment refs | `broadcasts:read`, sync |
| `search_broadcasts` | `query?`, `station_id?`, `topic_id?`, `date_from?`, `date_to?`, `language?`, `limit≤50`, `cursor?` | Broadcast matches with highlighted snippets/timestamps and provenance | `broadcasts:read`, sync |
| `search_radio_topics` | `query?`, `date_from?`, `date_to?`, `station_id?`, `limit` | Topics with counts/trend direction and method; empty states | `analysis:read`, sync |
| `find_mentioned_entities` | `broadcast_id?` or `query`, `entity_type?`, `date_from?`, `date_to?`, `limit` | Entities with mention counts, roles, evidence segments, verification | `entities:read`, sync |
| `analyze_radio_trends` | `topic_ids?`, `station_ids?`, `date_from`, `date_to`, `granularity` (`day`/`week`/`month`) | SQL-based counts, deltas, coverage; explicit method/caveats | `analysis:read`, sync |
| `compare_radio_coverage` | `station_ids[2..5]`, `topic_id?` or `query?`, date range | Coverage matrix, counts, source availability; no audience claims | `analysis:read`, sync |
| `find_radio_experts` | `query`, `topic_id?`, `limit`, `include_unverified?` | People with expertise evidence and roles; excludes incidental mentions; status shown | `entities:read`, sync |
| `recommend_collaborations` | `station_id?`, `organization_id?`, `limit` | Suggested matches with score breakdown, rationale, evidence, disclaimer | `collaborations:read`, sync (generation via admin/service) |
| `match_organization_to_station` | `organization_id`, `limit` | Suggested station matches with topic/geography/evidence and caveats | `collaborations:read`, sync |
| `match_brand_to_station` | `brand_entity_id` or `brand_name`, `topic_id?`, `region_code?`, `limit` | Suggested station matches; no audience statistics or prices; explicit limitations | `collaborations:read`, sync |
| `get_entity_profile` | `entity_id` | Person/organisation/location profile, aliases, mentions, relationships, expertise, provenance | `entities:read`, sync |

**Representative schemas**

```text
submit_audio_for_analysis(
  audio_id: UUID,
  station_id: UUID,
  title: str | None,
  description: str | None,
  broadcast_date: date | None,
  broadcast_time: time | None,
  options: {asr_model?: str, diarization?: false, language_hint?: "ar-TN"|"ar"|"fr"|"en"|"auto"},
  idempotency_key: str | None
) -> {job_id: UUID, status: "QUEUED", poll_after_seconds: int}
```

```text
search_broadcasts(
  query: str | None,
  station_id: UUID | None,
  topic_id: UUID | None,
  date_from: date | None,
  date_to: date | None,
  language: str | None,
  limit: int = 20,
  cursor: str | None = None
) -> {
  items: [{broadcast_id, title, station, date, snippet, start_ms}],
  next_cursor: str | None,
  total_estimate: int | None,
  meta: {request_id, query_mode: "fts+trigram"}
}
```

### E.8 MCP resources

| URI template | Content | Access |
|---|---|---|
| `tuniradio://stations/{slug}` | Station profile, claims, sources, broadcast summary | Public fields only |
| `tuniradio://broadcasts/{id}` | Broadcast metadata + summary; transcript via tool | Visibility enforced |
| `tuniradio://topics` | Full active topic taxonomy with parent/child and translations | Public |
| `tuniradio://entities/{id}` | Entity profile with aliases, verification, relationships | Public fields / visibility |
| `tuniradio://collaborations/{id}` | Confirmed/recorded collaboration with evidence | Approved/public only |
| `tuniradio://recommendations/{id}` | Recommendation with status and evidence, clearly marked suggested | Authorised read |

### E.9 Security, privacy and copyright controls

| Area | Control |
|---|---|
| Authentication | Argon2id password hashing; session cookie `HttpOnly`, `Secure`, `SameSite=Lax`; CSRF token; API tokens 256-bit random, stored as hash, shown once, scoped, expiring, revocable; MCP bearer token validation |
| Authorization | Role + scope checks in service layer; object ownership/visibility checks; admin-only publishing/settings; no client-side-only authz |
| Input/file validation | Allowlist MP3, WAV, M4A/MP4(AAC), OGG, WebM/Opus (for browser recordings); sniff magic bytes and `ffprobe`; check empty/corrupt; size/duration caps; filename sanitisation; quarantine rejected uploads |
| SSRF/proxy abuse | No arbitrary URL fetch/ingestion; uploads only via presigned storage; no open proxy; MCP upload returns storage URL, not server fetch |
| Storage | Private buckets; presigned PUT expiry ~10 min, GET expiry ~5–15 min; no public bucket/list; least-privilege credentials; worker read-only storage credential; object keys opaque UUIDs; checksum |
| Rate limiting/duplicates | IP/user/token limits; `Idempotency-Key`; per-user/global quotas; duplicate hash warning |
| Secrets | Environment/secret stores on Render/Modal; no hardcoded credentials; `.env.example` only placeholders; rotation runbook |
| Logging | Structured, request/job IDs; no tokens/passwords/transcript content; salted IP hash; audit actions |
| Database | TLS, least-privilege roles, migrations reviewed, backups limited on free tier (manual export/snapshot), no direct public DB access from browser |
| Privacy | Private by default; rights attestation; retention and deletion; no speaker identification from voice; PII minimisation; access controls on transcripts |
| Copyright | Upload only content the user is authorised to submit; no stream ripping/continuous capture; takedown/contact process; public sharing opt-in; evaluation corpus under permission; preserve source provenance |
| MCP | Resource server validates audience/expiry/scopes; no token passthrough; tools apply same policy as API; OAuth 2.1 upgrade path |

---

## F. Development roadmap

### F.1 Phase plan

| Phase | Scope | Depends on | Exit criteria (evidence required) |
|---|---|---|---|
| **0 — Research & architecture** | This report: alternatives, ASR, DB, Flask/MCP, roadmap, cost | — | Report presented; architecture and limits approved; no code written |
| **1 — Foundation** | Repo, Flask factory/blueprints, React/Vite shell, Neon project + Alembic, auth (session + API tokens), roles, error/logging, health checks, Render Docker deploy, CI (lint/tests/build) | Phase 0 approval | App reachable remotely; register/login/logout; protected route; admin bootstrap via CLI; migration runs; `/healthz`; CI green; no secrets committed |
| **2 — Station registry** | Station/source/claim schema, CRUD, directory UI, filters/search, data-source registry, initial curated dataset from HAICA/ONT/ERT/station sites | Phase 1 | Browse/search/filter stations; each profile shows source, verification status, last checked; admin/researcher can add claims; no fabricated fields; dataset reconciled |
| **3 — Audio upload & remote jobs** | Presigned upload, browser recorder (MediaRecorder, pause/resume/stop/preview), validation, job table/queue, Modal trigger + hourly sweeper, worker stub/smoke ASR, status UI, retry/cancel, quota counters | Phase 2 | End-to-end: login → select station → upload/record → remote storage → `QUEUED` job → Modal worker validates/normalises → completed stub/result → UI shows status; worker interruption and queue retry tested; no local runtime dependency |
| **4 — Tunisian ASR** | ASR adapter contract, Modal GPU deployment, FFmpeg normalisation, chunking/VAD, overlap reconstruction, timestamps, model registry, benchmark corpus/protocol, benchmark report | Phase 3 | Real ASR transcript for a Tunisian radio clip with segments/timestamps stored; benchmark report with raw/normalised WER/CER, CIs, cost, licence; selected default model; full acceptance test with real ASR |
| **5 — Broadcast intelligence** | Topic taxonomy, keyword classifier, language estimate, lightweight NER/dictionary + merge queue, extractive summaries, search (FTS + trigram), archive/transcript/analysis UI, dashboard real metrics | Phase 4 | Search by keyword/topic/station/date/entity; transcript viewer with timestamps; summaries labelled; topic/entity evidence links; empty states correct; no fabricated metrics; query performance acceptable |
| **6 — Ecosystem & collaboration** | Entity profiles, relationship extraction, expert discovery rules, rule-based weighted matching, recommendation evidence/explanations, review workflow, graph data/API (graph UI optional if data reliable) | Phase 5 | Experts only from interview/public evidence; recommendations show score breakdown, evidence, disclaimer; status workflow; confirmed collaborations separate; no audience stats |
| **7 — MCP** | Official MCP SDK server, tool/resource schemas, shared services, bearer auth/scopes, async job flow, MCP docs, contract tests, end-to-end MCP client test | Phase 6 (read tools can start after Phase 5) | External MCP client lists tools/resources; searches stations; creates upload ticket, submits after upload, polls, retrieves transcript/summary; unauthorized/out-of-scope calls fail correctly; same data as UI |
| **8 — Finalisation** | Security review, dependency audit, load/quota tests, failure injection, docs, deployment validation, changelog, limitations | Phase 7 | Security checklist passed; quota exhaustion/recovery tested; backup/export tested; docs complete; deployment reproducible |

### F.2 Milestones and dependencies

- **M1 (end Phase 1):** Remote authenticated foundation.
- **M2 (end Phase 2):** Verified radio directory with provenance.
- **M3 (end Phase 3):** Remote on-demand job pipeline operational with stub ASR.
- **M4 (end Phase 4):** Real Tunisian ASR and benchmark.
- **M5 (end Phase 5):** Searchable archive and analysis.
- **M6 (end Phase 6):** Evidence-backed collaboration intelligence.
- **M7 (end Phase 7):** MCP access for external agents.
- **M8 (end Phase 8):** Production-readiness within stated limits.

**Critical dependency:** Phase 3's acceptance test should not be declared complete on a local worker. It must use Modal and remote storage. Phase 4 may replace the stub with the selected ASR model without changing API/MCP contracts.

### F.3 Main technical and product risks

| Risk | Impact | Mitigation |
|---|---|---|
| Free-tier terms change | Architecture stops being free | Re-verify quotas each phase; adapters/providers isolated; fail-closed defaults; no paid fallback; documented exit path |
| Modal card/credit risk | Unwanted bill or paused GPU | Budget $30, spend limit $0/lowest; no Model APIs; app-level GPU-second cap; alerts; verify dashboard before first GPU call |
| Neon 5 GB storage/egress | Uploads fail or DB suspends mid-month | App quotas (4 GB object, job/day); 30-day retention; hourly sweeper; monitor; R2 profile only with explicit approval |
| Tunisian ASR accuracy | Low-quality archive/search | Benchmark; choose by downstream utility; label automatic; human review; store raw audio for reprocessing; keep adapter replaceable |
| Model licence issue | Must remove a model | Only Apache-2.0 default; licence registry; gated/NC models excluded; audit model revisions |
| Cold starts (Render ~1 min; Modal model load) | Poor UX; costs | Show job states/ETA; no blocking upload; small interim model; hourly sweeper; measure in Phase 4; optional UX polling |
| Render 512 MB combined Flask+MCP | OOM/crash | One worker; static SPA; lazy imports; measure RSS in Phase 7; fallback separate MCP only after free-host verification |
| JSON/Arabic FTS quality | Poor search recall | Normalise Derja orthography; `simple` + trigram; benchmark; optional `arabic` vector; semantic search only if measured |
| MCP auth complexity/standards | Client incompatibility | Bearer tokens with scopes first; contract tests; OAuth 2.1 via Neon Managed Better Auth if needed |
| Copyright/privacy | Takedown/legal exposure | Rights attestation, private default, retention, no stream capture, evaluation permissions, takedown workflow |
| Station data quality/counts | Misleading directory | Claim-level provenance; reconciliation; no official total without source; periodic verification |
| Scope creep | Project never reaches acceptance | Phase gates; v1 exclusions; no graph DB/vector/LLM/recommender ML before evidence |

---

## G. Cost feasibility

### G.1 Modelling assumptions

These are **planning assumptions, not measured benchmarks**. Phase 4 must replace them with measured billable seconds, storage overhead and egress.

| Assumption | Value |
|---|---|
| Average recording | 15 minutes |
| Source format | 64 kbps mono MP3 = 7.2 MB per 15 min (128 kbps doubles storage) |
| Retention | 30 days for original audio; transcripts/metadata retained |
| Derivative audio | Not persisted; normalised/chunked audio is local to worker temp disk |
| Days/month | 30 |
| Small model (interim) | Whisper-small CT2 int8, T4, 120 s billable per job including startup/model load/keep-alive, 4 CPU cores + 8 GiB |
| Heavy model (Jais) | Jais-ASR bf16, L4, 180 s billable per job, 4 CPU cores + 16 GiB |
| GPU rates (Appendix, source 1) | T4 $0.000150/s; L4 $0.000206/s; CPU $0.0000131/core/s; RAM $0.00000222/GiB/s |
| Worker egress | One download per recording + assumed 25% playback; excludes API/DB traffic |
| Transcript storage | ~50 KB per 15-min transcript/metadata in DB (rough order), more with indexes |

### G.2 Illustrative scenario table (15-minute recordings)

| Metric (30 days) | 5/day | 20/day | 100/day |
|---|---:|---:|---:|
| Recordings / month | 150 | 600 | 3,000 |
| Audio hours / month | 37.5 | 150 | 750 |
| Original storage added (30-day retention steady state) | **1.08 GB** | **4.32 GB** | **21.6 GB** |
| Worker download + 25% playback egress | 1.35 GB | 5.40 GB | 27.0 GB |
| Modal T4 small model (modeled at ~$0.026/job) | **$3.96** | **$15.85** | **$79.26** |
| Modal L4 Jais (modeled at ~$0.053/job, 180 s) | $7.94 | **$31.74** | $158.70 |
| Neon 5 GB object storage | Fits (22%) | Tight (86%; very little headroom) | Exceeds |
| Neon 5 GB egress | Fits (1.35 GB + API) | **Exceeds** | Exceeds |
| Neon 1 GB Postgres | Comfortable | Comfortable for 30-day pilot | Fills in roughly 2 months |
| Neon 100 CU-hours at 0.25 CU | Fits with hourly sweeper | Fits if traffic is not constant | Likely exceeds |
| Modal $30/month credit | Fits | Small model fits; Jais borderline/over | Exceeds |
| Render 750 h / 5 GB | Fits one service | Fits; monitor bandwidth | API/JSON still small, but GPU/DB are binding |
| **Verdict** | **$0 pilot feasible** | **Not on zero-card baseline; R2 profile + tuning may make it free, not guaranteed** | **Not free** |

**Sensitivity:**

- **30-minute recordings:** double storage, egress and compute. 5/day: about 2.16 GB steady, ~2.7 GB egress, ~$8 small-model compute — likely fits. 20/day: 8.64 GB and ~10.8 GB egress — fails Neon and is borderline/over Modal even with the small model; R2 would fix storage/egress but not the $30 compute guarantee. 100/day: not free.
- **60-minute recordings:** same logic times four; 5/day at 60 min is already ~4.32 GB steady and ~$16 small-model compute, with egress near 5 GB; treat as the practical ceiling and likely only with R2.
- **128 kbps uploads:** double audio storage; at 5/day 30-day retention that is 2.16 GB, still within Neon, but 20/day becomes 8.64 GB.
- **Retry/cold-start overhead:** every failed attempt adds billable seconds. The 120 s/180 s assumptions include one startup/keep-alive; real measurements may be higher. Set `max_attempts=3` and a per-month GPU-second guard.

### G.3 Provider free allowances used

| Provider | Allowance | Card | Hard stop? | Role |
|---|---|---|---|---|
| Render | 750 h/month, 1 web service, 0.1 CPU/512 MB, 5 GB outbound, 500 build min | No card to start | Without card, suspension at bandwidth; instance hours suspend all free services | Backend + MCP + SPA |
| Neon Free | 1 GB Postgres, 100 CU-h/month, 5 GB egress shared, 5 GB object storage, scale-to-zero 5 min | No | Yes, suspend/block at limits | DB + audio storage |
| Modal Starter | $30/month compute credit; T4/L4 per-second; 10 GPU concurrency etc. | **Yes** | Budget/spend limit can stop workloads; not a contractual zero-bill guarantee | ASR worker |
| R2 (optional) | 10 GB-month Standard, 1M Class A, 10M Class B, free egress | **Yes** | **No hard cap** | Optional storage profile |
| HF ZeroGPU (not used) | 5 min/day free account; Gradio only | No | Daily quota | Optional demo |
| Supabase (not used) | 500 MB DB, 1 GB storage, 5 GB egress, pauses after 7 days | No | Pause/limits | Rejected |
| Oracle (not used) | 2 OCPU/12 GB A1 always-free, 200 GB block, 10 TB egress | Verification | Idle reclamation; capacity | Alternative 3 |
| Kaggle/Colab (not used) | ~30 GPU-h/week Kaggle; variable Colab | Account | Session/suspension | Experiments only |

### G.4 Expected capacity and bottlenecks

1. **Storage/egress (primary bottleneck).** Neon's 5 GB object storage and 5 GB shared egress support the 5/day, 15-minute pilot with 30-day retention. They do not reliably support 20/day. R2 would relieve this but introduces uncapped billing risk.
2. **Modal compute credit (secondary bottleneck).** The small Apache model fits 5/day easily and likely 20/day on T4 ($16 modeled). Jais at 20/day is at or over $30 even before retries. 100/day is impossible.
3. **Neon compute hours (tertiary).** A frequent cron would keep compute awake and exhaust 100 CU-hours. Hourly sweeper, scale-to-zero, low CU size are required.
4. **Neon Postgres 1 GB.** Fine for pilot; at 100/day, transcript/segment/index growth could fill it in about two months. Archival/retention or paid DB would be required.
5. **Render 750 h.** One service only. Any second free web service, or keep-alive pings, risks exhausting the workspace hours. Serving audio through Flask would also consume bandwidth; direct storage uploads avoid that.
6. **Human/legal capacity.** Rights clearance, station data reconciliation and ASR evaluation are manual tasks; they are as important as infrastructure limits.

### G.5 Conditions under which the architecture stops being free

- Modal credit exceeded and spend limit not effective, or paid Model APIs accidentally enabled.
- Neon object storage > 5 GB, egress > 5 GB/month, compute > 100 CU-hours/month, or Postgres > 1 GB.
- Render > 750 instance hours (e.g., a second service), > 5 GB bandwidth with a card, or > 500 build minutes with a card.
- R2 optional profile exceeds free allowances and no app quota stops it.
- Provider removes/changes free tier; model licence changes; model grows beyond T4/L4 budget.
- More than 5 recordings/day or longer durations without adjusting limits and accepting non-zero cost risk.

When a limit is hit, the system must show an explicit “processing temporarily unavailable / quota reached” state, keep queued jobs and originals, and resume when quota resets or an administrator explicitly changes configuration. It must not silently upgrade, charge, or delete the recording.

### G.6 Path to paid capacity (explicit, not automatic)

If the project later needs more capacity, the same architecture can use paid Neon, R2 and Modal by configuration, with no redesign. That transition requires an explicit operator decision and environment change (e.g., `STORAGE_PROFILE=r2`, `ALLOW_PAID_PROVIDERS=true`), not an automatic fallback. No paid path should exist in the default configuration.

---

## H. Approval checklist and immediate next step

**Approval requested for:**

- [ ] Architecture baseline: Render + Neon (Postgres + Object Storage) + Modal + React-in-Flask.
- [ ] Storage profile: zero-card Neon (default) or R2 optional profile.
- [ ] Initial quotas: 5/day workspace, 2/day/user, 30 min max, 100 MB max, 30-day original retention.
- [ ] Modal budget: $30 workspace budget, $0/lowest spend limit, no Model APIs.
- [ ] Interim ASR and Phase 4 benchmark candidates; exclude FarukSTT/TuniSpeech/oddadmix from default use.
- [ ] MCP bearer-token auth for Phase 7; OAuth 2.1 as later hardening.
- [ ] v1 exclusions.

**After approval:** begin Phase 1 only. Do not deploy Modal GPU functions, bulk-import station data, or implement MCP until the relevant phase gate. Every phase report must state what was implemented, files changed, decisions, dependencies, tests run, results, deployment status, known issues and remaining tasks.

---

## Appendix — Sources (checked 25 December 2026)

1. **Modal pricing** — https://modal.com/pricing
2. **Modal billing** — https://modal.com/docs/guide/billing
3. **Modal budgets** — https://modal.com/docs/guide/budgets
4. **Render free services** — https://render.com/docs/free
5. **Render FAQ (bandwidth/limits)** — https://render.com/docs/faq
6. **Neon plans** — https://neon.com/docs/introduction/plans (updated 2026-12-23)
7. **Neon free plan limits FAQ** — https://neon.com/faqs/free-plan-limits-and-quotas
8. **Neon Object Storage overview and limits** — https://neon.com/docs/storage/overview (updated 2026-12-17)
9. **Neon Object Storage S3 compatibility** — https://neon.com/docs/storage/s3-compatibility
10. **Cloudflare R2 pricing** — https://developers.cloudflare.com/r2/pricing/ (updated 2026-12-15)
11. **Cloudflare R2 payment-method requirement (community answer)** — https://community.cloudflare.com/t/r2-free-tier-is-a-payment-method-required-on-the-free-plan/987997
12. **Cloudflare R2 no hard spending limit (community discussion)** — https://community.cloudflare.com/t/r2-free-tier-gb-month-usage-bucket-jurisdictions-and-hard-spending-limits/990227
13. **Cloudflare budget alerts** — https://developers.cloudflare.com/billing/manage/budget-alerts
14. **Cloudflare Workers pricing (Queues/Workers)** — https://developers.cloudflare.com/workers/platform/pricing/ (updated 2026-12-21)
15. **Cloudflare D1 pricing** — https://developers.cloudflare.com/d1/platform/pricing/
16. **Supabase pricing** — https://supabase.com/pricing
17. **Hugging Face ZeroGPU** — https://huggingface.co/docs/hub/en/spaces-zerogpu
18. **Hugging Face Spaces overview** — https://huggingface.co/docs/hub/spaces-overview
19. **Hugging Face manage Spaces (compute requires paid plan)** — https://huggingface.co/docs/huggingface_hub/en/guides/manage-spaces
20. **Kaggle efficient GPU usage** — https://www.kaggle.com/docs/efficient-gpu-usage
21. **Kaggle P100 retirement announcement** — https://www.kaggle.com/discussions/product-announcements/735239
22. **Google Colab FAQ (limits/restrictions)** — https://research.google.com/colaboratory/faq.html
23. **Oracle Cloud Always Free resources** — https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm
24. **Koyeb instances (free instance)** — https://www.koyeb.com/docs/reference/instances ; Koyeb pricing FAQ — https://www.koyeb.com/docs/faqs/pricing
25. **Fly.io free plan** — https://docs.fly.io/about/free-plan
26. **LinTO ASR Arabic Tunisia v0.1** — https://huggingface.co/linagora/linto-asr-ar-tn-0.1
27. **FarukSTT model API/card** — https://huggingface.co/medyas/FarukSTT ; original gated model metadata — https://huggingface.co/api/models/FARUKxAUTO/whisper-derja
28. **Jais-ASR** — https://huggingface.co/IFM/Jais-ASR
29. **TheBiggyBang whisper-small-tunisian-derja-ct2** — https://huggingface.co/TheBiggyBang/whisper-small-tunisian-derja-ct2
30. **TuniSpeech-AI whisper-tunisian-dialect** — https://huggingface.co/TuniSpeech-AI/whisper-tunisian-dialect
31. **oddadmix Whisperv3-tunisian-codeswitch** — https://huggingface.co/oddadmix/Whisperv3-tunisian-codeswitch
32. **SalahZa Code_Switched_Tunisian_Speech_Recognition** — https://huggingface.co/SalahZa/Code_Switched_Tunisian_Speech_Recognition
33. **MCP Python SDK — add to existing ASGI app** — https://py.sdk.modelcontextprotocol.io/run/asgi/
34. **MCP Python SDK — authorization** — https://py.sdk.modelcontextprotocol.io/v2/run/authorization
35. **MCP specification — authorization** — https://modelcontextprotocol.io/specification/latest/basic/authorization
36. **Neon Managed Better Auth OAuth Provider / MCP** — https://neon.com/docs/auth/guides/plugins/oauth-provider ; https://neon.com/docs/compute/functions/mcp-server
37. **PostgreSQL text search indexes** — https://www.postgresql.org/docs/current/textsearch-indexes.html
38. **PostgreSQL pg_trgm** — https://www.postgresql.org/docs/current/pgtrgm.html
39. **HAICA radios** — https://haica.tn/fr/radios ; public — https://haica.tn/fr/radios/radios-publiques ; private — https://haica.tn/fr/radios/radios-privees ; associative — https://haica.tn/fr/radios/radios-associatives
40. **Office National de la Télédiffusion — radios** — https://www.telediffusion.net.tn/radios_fm.html ; presentation — https://www.telediffusion.net.tn/presentation_n.html
41. **Établissement de la Radio Tunisienne** — https://radiotunisienne.tn/
42. **Media Ownership Monitor Tunisia — radio** — http://tunisia.mom-gmr.org/en/media/radio
43. **Internews Tunisia Media Landscape Assessment Update (March 2024)** — https://internews.org/wp-content/uploads/2024/05/Internews-Tunisia-Media-Landscape-Assessment-Update-%E2%80%93-2024-compressed.pdf
44. **Tounesna radio directory (discovery only)** — https://tounesna.org/direct/radio/publiques ; https://tounesna.org/direct/frequences
45. **Neon Postgres extensions (pg_trgm, pgvector)** — https://neon.com/docs/extensions/pg-extensions ; pgvector — https://neon.com/docs/extensions/pgvector
