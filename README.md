# GitQuest

**GitQuest** is an open-source GitHub repository intelligence platform built to help contributors evaluate project health, maintainer responsiveness, collaboration dynamics, and starter opportunities before writing a single line of code.

## Key Features
- **Transparent Health Score (0–100):** Weighted 5-pillar breakdown (*Maintenance Cadence*, *External PR Responsiveness*, *Bus Factor & Diversity*, *Issue Triage Velocity*, *Activity Stability*) plus `Active` / `Stable` / `Abandoned` classification.
- **Quest Board (OSS Readiness):** Compares community vs. core PR merge rates, measures median time-to-first-reply on external PRs, and surfaces open `good first issue` / `help wanted` issues.
- **Collaboration Network & Heatmap:** Interactive D3.js PR author ↔ reviewer graph with review bottleneck detection and a 52-week contribution heatmap.
- **Anomaly Detection & Grounded Briefs:** Rolling 12-week z-score activity spike alerts and grounded onboarding briefs (deterministic by default; optionally enhanced with `GEMINI_API_KEY` or `OPENAI_API_KEY`).
- **Side-by-Side Compare:** Benchmark 2–4 repositories across health pillars and contributor friendliness.

## Quick Start (Local Development — No Docker Required)

### 1. Backend (FastAPI + SQLite/PostgreSQL)
```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```
On first startup, GitQuest initializes the schema and seeds 3 representative OSS showcase repositories (`fastapi/fastapi`, `vitejs/vite`, and `legacy-ui/classic-grid`), while allowing live sync of any public GitHub `owner/repo`.

### 2. Frontend (React + Vite + TypeScript)
```powershell
cd frontend
npm run dev
```
Open `http://localhost:5173`.

## Docker Compose (PostgreSQL + Redis + ARQ Worker)
Copy `.env.example` to `.env`, set `USE_ARQ_WORKER=true`, and run:
```bash
docker compose up --build
```

## Running Tests
```powershell
cd backend
.\.venv\Scripts\pytest.exe
```
