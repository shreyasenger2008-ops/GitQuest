"""FastAPI application entrypoint for GitQuest."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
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
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next) -> Response:
    """Attach baseline HTTP security headers and prevent caching on auth routes."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.url.path.startswith("/api/auth"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

app.include_router(auth_router)
app.include_router(repos_router)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok", "service": "gitquest-api"}
