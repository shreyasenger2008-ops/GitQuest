# GitQuest

[![CI](https://github.com/shreyasenger2008-ops/GitQuest/actions/workflows/ci.yml/badge.svg)](https://github.com/shreyasenger2008-ops/GitQuest/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](backend/pyproject.toml)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6.svg)](frontend/package.json)

**Turn any public GitHub repository into a contributor readiness and maintenance intelligence dashboard before you open your first pull request.**

---

## Why GitQuest

Star counts and raw commit graphs hide whether an open-source repository actually welcomes external contributors. Before investing hours reading code and writing a patch, contributors cannot easily tell whether maintainers review outside PRs, how fast issues get triaged, or whether a project is silently slipping into backlog decay behind historical commit numbers. GitQuest analyzes GitHub REST and GraphQL activity to surface external PR merge rates, maintainer-specific first-response latency, bus factor risk, collaboration networks, and ranked starter issues in one place.

---

## Screenshots & Demo

Live demo: <ADD LINK AFTER DEPLOYING>

| Explore & 4-State Discovery | Repository Overview & Health Breakdown |
| :---: | :---: |
| ![Explore View](docs/screenshots/explore.png) | ![Dashboard Overview](docs/screenshots/dashboard-overview.png) |

| Quest Board (OSS Readiness) | Collaboration Network & Heatmap |
| :---: | :---: |
| ![Quest Board](docs/screenshots/quest-board.png) | ![Collaboration Network](docs/screenshots/collaboration-network.png) |

### Side-by-Side Repository Comparison
![Compare Repositories](docs/screenshots/compare.png)

> On first launch, GitQuest seeds four clearly labeled **Synthetic demo data** repositories (`demo-org/active-example`, `demo-org/stable-example`, `demo-org/at-risk-example`, `demo-org/abandoned-example`)—one per health state. Analyze any real public GitHub repository via the `owner/repo` analyze bar.

---

## Quick Start (Local SQLite, No Docker Required)

**Prerequisites:** Python 3.11+ and Node.js 20+ (with npm).

### 1. Start the Backend API (Terminal 1)

**macOS / Linux (`bash` / `zsh`):**
```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip && pip install -e ".[dev]"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv; .\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip; pip install -e ".[dev]"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 2. Start the Frontend App (Terminal 2)

```bash
cd frontend
npm install
npm run dev
```

### 3. Open GitQuest

Visit `http://localhost:5173`. Add a `GITHUB_FALLBACK_TOKEN` in `.env` (or pass a session PAT in the UI Capabilities modal) to enable full GraphQL review/timeline depth; without a token, GitQuest uses GitHub's unauthenticated REST API fallback.

---

## Docker Setup

Copy `.env.example` to `.env` and set `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, and (for production) a `>=32`-character `APP_SECRET_KEY`:

```bash
cp .env.example .env
```

- **Production-like stack** (multi-stage backend running as non-root `appuser` without `--reload`, Nginx serving `frontend/dist` with `/api` proxy, PostgreSQL 16, Redis 7, ARQ worker):
  ```bash
  docker compose up --build
  ```
- **Hot-reload development stack** (mounted `./backend` and `./frontend`, `uvicorn --reload`, Vite dev server):
  ```bash
  docker compose -f docker-compose.dev.yml up --build
  ```

PostgreSQL schema migrations are managed exclusively by Alembic (`001_initial` through `004_repo_is_demo`), executed via `alembic upgrade head` in the backend container startup command.

---

## How It Works

### System Architecture

GitQuest separates ingestion and analytics into decoupled stages so normalization and scoring remain pure Python with zero HTTP or ORM dependencies:

```mermaid
flowchart LR
  UI["React + TypeScript<br/>(Recharts, D3.js, TanStack Query)"] -->|REST JSON + HttpOnly Cookie| API["FastAPI Router<br/>(/repos, /quests, /network, /compare, /webhooks)"]
  API -->|Enqueue SyncJob| Worker["Async Worker<br/>(ARQ + Redis or in-process asyncio)"]
  Worker -->|1. Collection| GH["GitHubClient<br/>(GraphQL v4 + REST v3 + 301 Redirects)"]
  GH -->|2. Normalisation| Norm["normalizer.py<br/>(Pure dataclasses, role & PR-link signals)"]
  Norm -->|3. Analytics| Score["scoring.py<br/>(5-pillar health, shrinkage, 4-state, rollups)"]
  Score -->|4. Atomic Persistence| DB[("PostgreSQL 16 / SQLite<br/>(Single transaction snapshot swap)")]
  DB --> API
```

### Data Ingestion & Normalisation Flow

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
    API->>JobDB: Rate limit & queue cap check -> Create SyncJob
    API-->>User: job_id (frontend polls GET /api/jobs/{id})
    JobDB->>GH: Fetch repo bundle, PRs+reviews, issues+timeline
    GH->>Pure: Raw payloads -> NormalizedSyncBundle
    Pure->>Pure: Classify roles -> Compute maintainer reply times -> Score pillars
    Pure->>SnapDB: BEGIN -> Delete old children -> Insert snapshot -> COMMIT
    Note over JobDB,SnapDB: On any error, SnapDB rolls back cleanly (prior snapshot preserved)
    JobDB->>JobDB: Mark SyncJob completed (100%) or failed
  end
```

### Health Scoring Methodology (`0–100`)

Each repository is scored across five equally weighted (`20 pts` max) pillars:

| Pillar | Max | Signals & Calibration |
| :--- | :--- | :--- |
| **Maintenance Cadence** | 20 | Active non-bot commit/PR-merge weeks in the last 90 days + release recency (`180d` / `365d` bonus). |
| **External PR Responsiveness** | 20 | Maintainer-specific median first-reply latency + Bayesian-smoothed merge rate `(merged + 2.5) / (closed_or_merged + 5.0)`. Capped at `14/20` (`<3` PRs), `17/20` (`<5` PRs), `13.5/20` (`>7d` median reply), and `10/20` (`>14d` median reply). |
| **Bus Factor & Diversity** | 20 | `min(overall_bus_factor, maintainer_bus_factor)` at 80% activity coverage; penalizes `>=75%` single-reviewer concentration; caps historical-only committers at `10/20`. |
| **Issue Triage Velocity** | 20 | 90-day issue resolution ratio + median maintainer first-reply latency (`<=24h` / `72h` / `168h`). |
| **Activity Stability** | 20 | Proportion of active non-zero weeks across the trailing 26 weeks. |

### Maintainer Identification Methodology

GitQuest never promotes historical committers to active maintainers on historical commit count alone. Roles are assigned with explicit provenance (`role_method`) and confidence (`role_confidence`):

| Priority | Signal | Assigned Role | Method (`role_method`) | Confidence |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Known bot login / `*[bot]` | `bot` | `bot_pattern` | `high` |
| 2 | `authorAssociation` in `OWNER`, `MEMBER`, `COLLABORATOR` | `maintainer` | `github_association` | `high` |
| 3 | Login matches repository `owner` | `maintainer` | `repo_owner` | `high` |
| 4 | `>= 2` PR reviews given or `>= 2` core merges | `maintainer` | `review_activity` | `medium` |
| 5 | `1` PR review + `>= 5` commits | `maintainer` | `review_and_commits` | `medium` |
| 6 | Historical commits only (`0` PRs/reviews in window) | `historical_committer` | `historical_commits` | `low` |
| 7 | External PR author | `external` | `external_pr` | `high` |

### Database Schema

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

## Design Decisions

- **Why Bayesian shrinkage on PR merge rate:** A repository with 2/2 merged external PRs has a raw merge rate of 100%, which would otherwise rank alongside a project merging 45/48 PRs. Smoothing toward a 50% prior `(merged + 2.5) / (closed_or_merged + 5.0)` and capping pillar scores below 5 PRs prevents tiny samples from inflating scores.
- **Why separate maintainer response time from first human response time:** If an outside contributor comments on a new PR after 10 minutes while maintainers take 9 days to review it, measuring generic first-non-author comments hides review latency. GitQuest tracks both metrics separately.
- **Why 4 maintenance states instead of Active / Abandoned:** Low commit churn does not equal abandonment—stable libraries routinely go months between releases while answering issues promptly. Distinguishing **Active**, **Stable**, **At Risk**, and **Abandoned** avoids penalizing finished, well-tended libraries while catching silent backlog decay early.
- **Security defaults:** GitHub OAuth requests only `read:user` scope, stores sessions in `HttpOnly` `SameSite=Lax` cookies (24h JWT lifetime), enforces sliding-window IP rate limits and active job caps on `POST /api/repos/analyze` (`X-Forwarded-For` is ignored unless `TRUST_PROXY_HEADERS=true` behind a trusted proxy), and restricts CORS methods/headers based on `ENVIRONMENT`.

---

## Limitations

- **Unauthenticated REST mode:** Without `GITHUB_FALLBACK_TOKEN`, GitHub OAuth, or a session PAT, unauthenticated GitHub REST calls are capped at 60 req/hr per IP and lack nested GraphQL review/timeline fields, lowering confidence ratings to `medium`/`low`.
- **Bounded sync window:** Ingestion covers the trailing `365` days up to `300` PRs and `250` issues (`MAX_PRS_PER_SYNC` / `MAX_ISSUES_PER_SYNC`) to avoid monorepo timeouts; truncated snapshots are flagged `medium` confidence.
- **Heuristic quest ranking:** Starter issue difficulty (`starter` / `intermediate` / `advanced`) and opportunity scores rely on GitHub metadata (labels, assignees, linked open/merged PRs, maintainer replies, comment contention, age) rather than codebase static analysis.
- **Docker image runtime:** Multi-stage Dockerfiles and PostgreSQL + Redis Compose definitions are included for containerized deployments, while automated CI tests run against SQLite + in-memory rate limiting.

---

## Roadmap

- Incremental delta syncing (`since` cursors / conditional ETag requests) for high-volume monorepos
- Webhook-triggered differential updates on `pull_request` and `issues` events beyond `push` invalidation
- Custom repository watchlists and weekly health regression digests
- Saved comparison presets and shareable PNG/CSV snapshot exports

---

## Verification

Run linting, backend tests (`31` pytest tests across API routes, Alembic migrations, scoring, security, and sync worker), frontend tests (`4` Vitest + React Testing Library tests), and the production frontend build locally:

**macOS / Linux:**
```bash
cd backend && ruff check app tests && pytest -v
cd ../frontend && npm test && npm run build
```

**Windows PowerShell:**
```powershell
cd backend; .\.venv\Scripts\ruff.exe check app tests; .\.venv\Scripts\pytest.exe -v
cd ..\frontend; npm test; npm run build
```
