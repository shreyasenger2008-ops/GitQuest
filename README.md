# GitQuest

**GitQuest** is an open-source GitHub repository intelligence platform built to help contributors evaluate project health, maintainer responsiveness, collaboration dynamics, and starter opportunities before writing a single line of code.

---

## Key Features
- **4-State Maintenance Classification:** Distinguishes **Active**, **Stable** (mature/low-churn with clean maintenance), **At Risk** (declining responsiveness or maintainer bottlenecks), and **Abandoned** (multi-signal maintenance & backlog decay—never flagged by low commits alone).
- **Transparent Health Score (`0–100`) & Confidence:** Five weighted dimensions (*Maintenance Cadence*, *External PR Responsiveness*, *Bus Factor & Maintainer Concentration*, *Issue Triage Velocity*, *Activity Stability*), each with detailed explanations and `high` / `medium` / `low` confidence indicators.
- **Quest Board (OSS Readiness):** Separates **first-time** vs. **returning external** vs. **core** PR merge rates, measures median time-to-first-reply, and ranks open issues by **difficulty** (`starter` / `intermediate` / `advanced`) and **opportunity score**.
- **Collaboration Network & Heatmap:** Interactive D3.js PR author ↔ reviewer graph with review concentration detection and a 52-week contribution heatmap.
- **Grounded Contributor Briefs:** Summarizes recent momentum with clickable links to supporting PRs and issues (works deterministically without an API key, or with `GEMINI_API_KEY` / `OPENAI_API_KEY`).
- **Compare & Discovery:** Filter analyzed repositories by status, language, minimum health, and sort order, and benchmark up to 4 repositories side-by-side.

---

## Prerequisites
- **Python 3.11+**
- **Node.js 20+** and **npm**
- *(Optional, for Docker mode)* **Docker** & **Docker Compose**

---

## Approach 1: Local Development (SQLite + In-Process Async Worker, No Docker Required)

### 1. Backend Setup & Run

**macOS / Linux (`bash` / `zsh`):**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e ".[dev]"
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

**Windows (PowerShell):**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

On first startup, GitQuest creates `backend/gitquest.db` and seeds 5 representative showcase repositories across all four health states (`Active`, `Stable`, `At Risk`, `Abandoned`), while supporting live analysis of any public GitHub `owner/repo`.

### 2. Frontend Setup & Run (Second Terminal)

**macOS / Linux & Windows PowerShell:**
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`.

---

## Approach 2: Docker Compose (PostgreSQL 16 + Redis 7 + ARQ Worker)

1. Copy `.env.example` to `.env` at the repository root and configure secrets (see below).
2. Start all services:
   ```bash
   docker compose up --build
   ```
   This starts `postgres`, `redis`, FastAPI `backend` (`:8000` with `alembic upgrade head`), the ARQ `worker`, and `frontend` (`:5173`).

---

## Configuring `.env`

Copy `.env.example` to `.env` in the repo root (`cp .env.example .env` on macOS/Linux or `Copy-Item .env.example .env` on Windows):

| Variable | Required? | Purpose |
| :--- | :--- | :--- |
| `ENVIRONMENT` | Optional (`development`) | Set to `production` when deploying (disables debug docs and enforces strong `APP_SECRET_KEY`). |
| `APP_SECRET_KEY` | Prod only | Leave blank in local dev (ephemeral random secret generated). In production, set a `>=32` char random string (`openssl rand -hex 32`). |
| `GITHUB_FALLBACK_TOKEN` | Recommended | Read-only GitHub PAT (`public_repo`) to raise API quota from 60/hr to 5,000/hr and unlock GraphQL PR review networks & response-time metrics. *(You can also paste a session-only PAT inside the UI via **Public Mode**.)* |
| `GITHUB_CLIENT_ID` / `GITHUB_CLIENT_SECRET` | Optional | Enables **Sign in with GitHub** OAuth flow. Callback URL: `http://localhost:8000/api/auth/github/callback`. |
| `GITHUB_WEBHOOK_SECRET` | Optional | HMAC-SHA256 secret for `POST /api/webhooks/github` signed re-sync triggers. |
| `GEMINI_API_KEY` or `OPENAI_API_KEY` | Optional | Enables LLM-written Contributor Briefs; without either key, GitQuest uses its deterministic metrics-grounded brief. |

> **Never commit `.env`, `*.db`, `*.key`, `*.pem`, `.venv/`, or `node_modules/`.** They are excluded in `.gitignore`.

---

## Testing & Verifying GitHub API Integration

### Automated Test Suite
**macOS / Linux:**
```bash
cd backend
source .venv/bin/activate
ruff check app tests
pytest -v
```

**Windows PowerShell:**
```powershell
cd backend
.\.venv\Scripts\ruff.exe check app tests
.\.venv\Scripts\pytest.exe -v
```

### Production Frontend Build Verification
```bash
cd frontend
npm run build
```

### Live GitHub API Integration Smoke Check
1. Start the backend (`:8000`) and frontend (`:5173`).
2. Open `http://localhost:5173`, enter a public repository such as `pallets/itsdangerous` or `pallets/flask`, and click **Analyze** (or click **Public Mode** in the header to paste a session GitHub PAT for GraphQL review graphs).
3. Or trigger an analysis directly via API:
   ```bash
   curl -X POST http://127.0.0.1:8000/api/repos/analyze \
     -H "Content-Type: application/json" \
     -d '{"repo": "pallets/itsdangerous"}'
   ```
   Poll `GET http://127.0.0.1:8000/api/jobs/<job_id>` until `status` is `completed`, then inspect `GET http://127.0.0.1:8000/api/repos/pallets/itsdangerous/overview`.

---

## Troubleshooting

- **Vite `Permission denied` when running `npm run build` / `npm run dev` (especially from an extracted ZIP):**
  Never reuse pre-bundled `node_modules` across OSes or ZIP archives. Delete `frontend/node_modules` and reinstall cleanly:
  ```bash
  cd frontend
  rm -rf node_modules
  npm install
  npm run build
  ```
- **GitHub API `429` / Rate Limit Reached:**
  Unauthenticated GitHub REST requests are limited to 60/hr per IP. Click **Public Mode** in the top navigation bar to supply a session-only GitHub PAT, or set `GITHUB_FALLBACK_TOKEN` in `.env` and restart the backend.
- **Port `8000` or `5173` already in use:**
  Pass `--port <other_port>` to `uvicorn` or `vite`, and update `VITE_API_BASE_URL` in `.env` if changing the backend port.
- **Database schema out of sync after pulling updates (local SQLite):**
  Stop the backend, remove `backend/gitquest.db`, and restart `uvicorn` to recreate and re-seed the showcase database cleanly.

---

## Architecture

GitQuest separates ingestion and scoring into five isolated stages so analytics can be tested and evolved independently of HTTP transport and database persistence:

```text
GitHubClient (REST / GraphQL)
  → normalizer.py (Pure dataclasses, maintainer & PR/issue signal extraction)
  → scoring.py    (Pure 5-pillar health, 4-state status, small-sample shrinkage, Quest ranking)
  → sync_service  (Atomic SQLAlchemy transaction; failed syncs preserve prior snapshot)
  → FastAPI API   (/overview, /quests, /network, /compare, /webhooks/github)
```

---

## Production Deployment

1. **Database & Queue:** Provision **PostgreSQL 16** and **Redis 7** (e.g., via `docker-compose.yml` or managed services).
2. **Environment Variables:** Set `ENVIRONMENT=production`, a strong `APP_SECRET_KEY` (`>=32` chars; `openssl rand -hex 32`), `TOKEN_ENCRYPTION_KEY`, `DATABASE_URL`, `REDIS_URL`, `USE_ARQ_WORKER=true`, `FRONTEND_URL`, and GitHub OAuth / `GITHUB_FALLBACK_TOKEN` / `GITHUB_WEBHOOK_SECRET`.
3. **Run Migrations & Start Services:**
   ```bash
   cd backend
   alembic upgrade head
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   # Separate worker process:
   arq app.worker.main.WorkerSettings
   ```
4. **Frontend Build:** Run `npm ci && npm run build` inside `frontend/` and serve `frontend/dist/` behind a reverse proxy or static host (e.g., Vercel), routing `/api/*` to the FastAPI origin.

---

## Known Limitations & Design Tradeoffs

- **Unauthenticated Public Mode vs. GraphQL Depth:** Without a `GITHUB_FALLBACK_TOKEN`, GitHub OAuth login, or a session PAT, GitQuest uses GitHub's unauthenticated REST fallback (60 req/hr per IP). REST list endpoints do not return nested PR review edges or issue comment author associations/timestamps, so review networks and first-reply times are marked as *unavailable* (lowering confidence) until a token is provided.
- **Rolling 12-Month Bounded Window:** Detailed PR, review, and issue analysis is bounded to the last `365` days (`MAX_PRS_PER_SYNC=300`, `MAX_ISSUES_PER_SYNC=250`) to prevent timeouts on massive monorepos. Large repositories exceeding those caps are flagged with `medium` confidence.
- **Maintainer Role Inference:** Maintainer identification combines explicit GitHub `authorAssociation`, repository ownership, and PR review activity. Contributors with historical commits but no PR/review activity in the 12-month window are labeled `historical_committer` (`low` confidence) rather than active maintainers.
- **Heuristic Quest Difficulty & Opportunity Scores:** Issue difficulty and opportunity scores are derived from GitHub labels, assignees, linked PRs, comment counts, maintainer replies, and age—not static code complexity analysis.
- **Docker Stack Not Verified Locally:** `docker-compose.yml` and `alembic` migrations (`001_initial`, `002_maintainer_quest`) are included, while automated tests and local verification were run against SQLite + in-process `asyncio` tasks.
