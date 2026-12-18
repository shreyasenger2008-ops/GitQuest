# GitQuest

[![CI](https://github.com/shreyasenger2008-ops/GitQuest/actions/workflows/ci.yml/badge.svg)](https://github.com/shreyasenger2008-ops/GitQuest/actions/workflows/ci.yml)

**GitQuest** is an open-source GitHub repository intelligence platform built to help contributors evaluate project maintenance, maintainer responsiveness, collaboration dynamics, and starter opportunities before writing a single line of code.

---

## Dashboard Tour

| Explore & 4-State Discovery | Repository Overview & Health Breakdown |
| :---: | :---: |
| ![Explore View](docs/screenshots/explore.png) | ![Dashboard Overview](docs/screenshots/dashboard-overview.png) |

| Quest Board (OSS Readiness) | Collaboration Network & Heatmap |
| :---: | :---: |
| ![Quest Board](docs/screenshots/quest-board.png) | ![Collaboration Network](docs/screenshots/collaboration-network.png) |

### Side-by-Side Repository Comparison
![Compare Repositories](docs/screenshots/compare.png)

---

## Key Capabilities
- **4-State Maintenance Classification:** Distinguishes **Active**, **Stable** (mature/low-churn with continued maintenance), **At Risk** (declining responsiveness or maintainer concentration), and **Abandoned** (archived or multi-signal maintenance & backlog decay—never flagged by low commits alone).
- **Maintainer-Specific vs. Human Response Time:** Separates *Time to First Human Response* from *Time to First Maintainer Response* so early comments from non-maintainers never mask maintainer review latency.
- **Statistically Calibrated Health Score (`0–100`) & Confidence:** Applies Bayesian shrinkage on small PR samples, confidence-aware caps, observation denominators (`n=...`, `merged/closed`), and `high` / `medium` / `low` confidence ratings across all five pillars.
- **Quest Board (OSS Readiness):** Breaks down **first-time**, **returning external**, and **core** PR outcomes and ranks open issues by **difficulty** (`starter` / `intermediate` / `advanced`) and **opportunity score** (accounting for assignees, linked open/merged PRs, maintainer replies, comment contention, and staleness).
- **Collaboration Network & Heatmap:** Interactive D3.js PR author ↔ reviewer force graph with review concentration alerts and a 52-week activity heatmap.
- **Grounded Contributor Briefs:** Summarizes current momentum with clickable `PR #...` and `Issue #...` evidence links (deterministic by default without any AI key; optionally enhanced with `GEMINI_API_KEY` or `OPENAI_API_KEY`).

---

## System Architecture

GitQuest separates ingestion and analytics into five decoupled stages so normalization and scoring remain pure Python with zero HTTP or ORM dependencies:

```mermaid
flowchart LR
  UI["React + TypeScript<br/>(Recharts, D3.js, TanStack Query)"] -->|REST JSON| API["FastAPI Router<br/>(/repos, /quests, /network, /compare, /webhooks)"]
  API -->|Enqueue SyncJob| Worker["Async Worker<br/>(ARQ + Redis or in-process asyncio)"]
  Worker -->|1. Collection| GH["GitHubClient<br/>(GraphQL v4 + REST v3 + 301 Redirects)"]
  GH -->|2. Normalisation| Norm["normalizer.py<br/>(Pure dataclasses, role & PR-link signals)"]
  Norm -->|3. Analytics| Score["scoring.py<br/>(5-pillar health, shrinkage, 4-state, rollups)"]
  Score -->|4. Atomic Persistence| DB[("PostgreSQL 16 / SQLite<br/>(Single transaction snapshot swap)")]
  DB --> API
```

---

## Data Ingestion & Normalisation Flow

```mermaid
sequenceDiagram
  actor User
  participant API as FastAPI
  participant JobDB as SyncJob Session
  participant GH as GitHubClient (REST/GraphQL)
  participant Pure as normalizer.py + scoring.py
  participant SnapDB as Snapshot Transaction

  User->>API: POST /api/repos/analyze (owner/repo)
  alt Cached within 12h TTL
    API-->>User: cached: true
  else Fresh or Forced Sync
    API->>JobDB: Create SyncJob (queued)
    API-->>User: job_id (frontend polls GET /api/jobs/{id})
    JobDB->>GH: Fetch repo bundle, PRs+reviews, issues+timeline
    GH->>Pure: Raw payloads -> NormalizedSyncBundle
    Pure->>Pure: Classify roles -> Compute maintainer reply times -> Score pillars
    Pure->>SnapDB: BEGIN -> Delete old children -> Insert snapshot -> COMMIT
    Note over JobDB,SnapDB: On any error, SnapDB rolls back cleanly (prior snapshot preserved)
    JobDB->>JobDB: Mark SyncJob completed (100%) or failed
  end
```

---

## Health Scoring Methodology

Each repository receives a `0–100` score across five equally weighted (`20 pts` max) pillars:

| Pillar | Max | Signals & Calibration |
| :--- | :--- | :--- |
| **Maintenance Cadence** | 20 | Active non-bot commit/PR-merge weeks in the last 90 days + release recency (`180d` / `365d` bonus). |
| **External PR Responsiveness** | 20 | **Maintainer-specific** median first-reply latency + Bayesian-smoothed merge rate `(merged + 2.5) / (closed_or_merged + 5.0)`. Capped at `14/20` (`<3` PRs), `17/20` (`<5` PRs), `13.5/20` (`>7d` median reply), and `10/20` (`>14d` median reply). |
| **Bus Factor & Diversity** | 20 | `min(overall_bus_factor, maintainer_bus_factor)` at 80% activity coverage; penalizes `>=75%` single-reviewer concentration; caps historical-only committers at `10/20`. |
| **Issue Triage Velocity** | 20 | 90-day issue resolution ratio + median maintainer first-reply speed (`<=24h` / `72h` / `168h`). |
| **Activity Stability** | 20 | Proportion of active non-zero weeks across the trailing 26 weeks. |

### 4-State Maintenance Classification
- **Active:** `>= 8` non-bot commits/merges in 90 days or `>= 4` active weeks (unless slow `>7d` replies + `<25%` external merge rate indicate `At Risk`).
- **Stable:** Low commit volume, *but* not archived, with clean backlog (`<= 20` open issues & `>= 60%` close ratio), release within 365 days, or `<= 96h` issue response latency.
- **At Risk:** Slowing cadence paired with unreviewed external PRs (`>= 3`), single-maintainer bottlenecks with slow replies, or deteriorating responsiveness.
- **Abandoned:** Archived on GitHub, *or* 0 commits/merges in 180d + no release in 365d combined with stale push (`> 365d`) or decaying backlog (`< 40%` issue resolution / unanswered PRs / `> 25` open issues).

---

## Maintainer Identification Methodology

GitQuest never promotes historical committers to active maintainers on commit count alone. Roles are assigned in priority order with explicit provenance (`role_method`) and confidence (`role_confidence`):

| Priority | Signal | Assigned Role | Method (`role_method`) | Confidence |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Known bot login / `*[bot]` | `bot` | `bot_pattern` | `high` |
| 2 | `authorAssociation` in `OWNER`, `MEMBER`, `COLLABORATOR` | `maintainer` | `github_association` | `high` |
| 3 | Login matches repository `owner` | `maintainer` | `repo_owner` | `high` |
| 4 | `>= 2` PR reviews given or `>= 2` core merges | `maintainer` | `review_activity` | `medium` |
| 5 | `1` PR review + `>= 5` commits | `maintainer` | `review_and_commits` | `medium` |
| 6 | Historical commits only (`0` PRs/reviews in window) | `historical_committer` | `historical_commits` | `low` |
| 7 | External PR author | `external` | `external_pr` | `high` |

---

## Database Schema (ER Diagram)

```mermaid
erDiagram
  users ||--o{ sync_jobs : requests
  repositories ||--o{ sync_jobs : tracks
  repositories ||--o{ repo_contributors : summarizes
  contributors ||--o{ repo_contributors : participates
  repositories ||--o{ pull_requests : contains
  contributors ||--o{ pull_requests : authors
  pull_requests ||--o{ pr_reviews : receives
  contributors ||--o{ pr_reviews : submits
  repositories ||--o{ issues : contains
  repositories ||--o{ weekly_activity_rollups : aggregates
```

---

## Limitations & Confidence Interpretation

- **Confidence Badges (`HIGH` / `MEDIUM` / `LOW`):** Reflect sample size (`n` PRs/issues) and whether GraphQL review/comment timestamps were available.
- **Unauthenticated Public Mode vs. GraphQL Depth:** Without `GITHUB_FALLBACK_TOKEN`, GitHub OAuth, or a session PAT, GitQuest uses GitHub's unauthenticated REST fallback (60 req/hr per IP). REST list endpoints omit nested PR review edges and issue comment author associations, so review networks and first-reply timings are explicitly marked *unavailable* (`medium`/`low` confidence) rather than scored as `0`.
- **Rolling 12-Month Bounded Window:** Detailed PR, review, and issue ingestion covers the trailing `365` days (`MAX_PRS_PER_SYNC=300`, `MAX_ISSUES_PER_SYNC=250`) to avoid monorepo timeouts; truncated repositories are flagged `medium` confidence.
- **Heuristic Quest Ranking:** Issue difficulty and opportunity scores use GitHub metadata (labels, assignees, linked open/merged PRs, maintainer replies, comment contention, age) rather than AST/complexity analysis.
- **Docker Runtime Verification:** `docker-compose.yml` and `alembic` migrations (`001_initial`, `002_maintainer_quest`, `003_maintainer_response`) are provided for PostgreSQL + Redis + ARQ; automated tests and live browser runs in this environment ran against SQLite + in-process `asyncio`.

---

## Prerequisites
- **Python 3.11+**
- **Node.js 20+** and **npm**
- *(Optional, for Docker mode)* **Docker** & **Docker Compose**

---

## Local Development (SQLite + In-Process Worker, No Docker Required)

### 1. Backend Setup & Run
**macOS / Linux (`bash` / `zsh`):**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On first startup, GitQuest creates `backend/gitquest.db` and seeds 4 clearly labeled synthetic demo repositories (`demo-org/active-example`, `demo-org/stable-example`, `demo-org/at-risk-example`, `demo-org/abandoned-example` — one per health state). Use the **Analyze** bar in the header or Explore page to run live analytics on any real GitHub repository.

### 2. Frontend Setup & Run (Second Terminal)
```bash
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

---

## Docker Compose & Production Deployment

1. Copy `.env.example` to `.env` (`cp .env.example .env` or `Copy-Item .env.example .env`).
2. Start PostgreSQL 16, Redis 7, FastAPI backend (runs `alembic upgrade head`), ARQ worker, and frontend:
   ```bash
   docker compose up --build
   ```
3. **Standalone Production Checklist:** Set `ENVIRONMENT=production`, `APP_SECRET_KEY` (`>=32` random chars via `openssl rand -hex 32`), `TOKEN_ENCRYPTION_KEY`, `DATABASE_URL`, `REDIS_URL`, `USE_ARQ_WORKER=true`, `FRONTEND_URL`, and GitHub OAuth / `GITHUB_FALLBACK_TOKEN` / `GITHUB_WEBHOOK_SECRET`. Run `alembic upgrade head`, start `uvicorn app.main:app` + `arq app.worker.main.WorkerSettings`, and serve `frontend/dist` (`npm ci && npm run build`).

---

## Test Coverage & Verification

The automated suite (`19` tests across [test_api.py](backend/tests/test_api.py), [test_scoring.py](backend/tests/test_scoring.py), and [test_sync_worker.py](backend/tests/test_sync_worker.py)) covers:
- Atomic sync persistence & failed-sync snapshot preservation + repeat-sync idempotency
- Maintainer vs. human first-response time separation & `ConnectedEvent` / `CrossReferencedEvent` linked-PR detection
- Small-sample (`2/2`) Bayesian shrinkage, empty repos, slow-review caps, and 4-state / archived repo classification
- Multi-page GraphQL pagination, `301` moved-repo redirects, `429` rate-limit reset messages, signed webhooks, and security headers

**macOS / Linux:**
```bash
cd backend
source .venv/bin/activate
ruff check app tests
pytest -v

cd ../frontend
npm run build
```

**Windows PowerShell:**
```powershell
cd backend
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\pytest.exe -v

cd ..\frontend
npm run build
```

---

## Troubleshooting

- **Vite `Permission denied` after extracting a ZIP:** Delete `frontend/node_modules` and reinstall cleanly (`rm -rf node_modules && npm install && npm run build`).
- **GitHub API `429` / Rate Limit Reached:** Unauthenticated REST calls are capped at 60/hr per IP. Click **Public Mode** in the top navbar to enter a session-only GitHub PAT, or set `GITHUB_FALLBACK_TOKEN` in `.env`.
- **SQLite schema mismatch after pulling updates:** Stop the backend, delete `backend/gitquest.db`, and restart `uvicorn`.
