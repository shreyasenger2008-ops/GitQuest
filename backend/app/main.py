"""FastAPI application entrypoint for GitQuest."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.repos import router as repos_router
from app.core.config import get_settings
from app.db.seed import seed_demo_repositories_if_empty
from app.db.session import AsyncSessionLocal, init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Ensure schema exists and seed showcase OSS repositories if empty."""
    await init_db()
    async with AsyncSessionLocal() as session:
        await seed_demo_repositories_if_empty(session)
    yield


settings = get_settings()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url, "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(repos_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "service": "gitquest-api"}
