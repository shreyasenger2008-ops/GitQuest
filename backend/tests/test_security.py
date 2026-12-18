"""Security, OAuth cookie session, CORS, rate limiting, and worker logging tests."""

import logging
from collections.abc import AsyncGenerator
from unittest.mock import AsyncMock

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.core.rate_limit import reset_rate_limiter
from app.core.security import SESSION_COOKIE_NAME, create_oauth_state, create_session_jwt
from app.db.models import SyncJob
from app.db.seed import seed_demo_repositories_if_empty
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    reset_rate_limiter()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as seed_session:
        await seed_demo_repositories_if_empty(seed_session)

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()
    reset_rate_limiter()
    await engine.dispose()


def test_session_jwt_default_lifetime_is_24_hours() -> None:
    settings = get_settings()
    token = create_session_jwt(user_id=7, github_login="octocat")
    payload = jwt.decode(token, settings.app_secret_key, algorithms=["HS256"])
    assert payload["exp"] - payload["iat"] == 24 * 3600


def test_cors_origins_exclude_localhost_in_production() -> None:
    prod_settings = Settings(
        environment="production",
        app_secret_key="a" * 40,
        frontend_url="https://gitquest.app",
        cors_extra_origins="https://preview.gitquest.app, https://admin.gitquest.app/",
    )
    assert prod_settings.get_cors_origins() == [
        "https://gitquest.app",
        "https://preview.gitquest.app",
        "https://admin.gitquest.app",
    ]

    dev_settings = Settings(
        environment="development",
        frontend_url="http://localhost:5173",
    )
    assert dev_settings.get_cors_origins() == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]


async def test_cors_preflight_allows_restricted_methods_and_headers(client: AsyncClient) -> None:
    resp = await client.options(
        "/api/repos",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        },
    )
    assert resp.status_code == 200
    allowed_methods = {m.strip() for m in resp.headers["access-control-allow-methods"].split(",")}
    assert allowed_methods == {"GET", "POST", "OPTIONS"}
    allowed_headers = {h.strip().lower() for h in resp.headers["access-control-allow-headers"].split(",")}
    assert {"authorization", "content-type"}.issubset(allowed_headers)
    assert "x-custom-secret" not in allowed_headers

    disallowed_method = await client.options(
        "/api/repos",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "DELETE",
        },
    )
    assert disallowed_method.status_code == 400


async def test_oauth_login_requests_read_user_scope_only(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "test-client-secret")
    get_settings.cache_clear()
    try:
        resp = await client.get("/api/auth/github/login", follow_redirects=False)
        assert resp.status_code == 307
        location = resp.headers["location"]
        assert "scope=read%3Auser" in location
        assert "public_repo" not in location
    finally:
        get_settings.cache_clear()


async def test_oauth_callback_sets_httponly_cookie_and_logout_clears(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "test-client-secret")
    get_settings.cache_clear()

    class _FakeResp:
        def __init__(self, status_code: int, data: dict) -> None:
            self.status_code = status_code
            self._data = data

        def json(self) -> dict:
            return self._data

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

        async def post(self, url: str, **kwargs) -> _FakeResp:
            return _FakeResp(200, {"access_token": "gho_fake_token"})

        async def get(self, url: str, **kwargs) -> _FakeResp:
            return _FakeResp(
                200,
                {
                    "id": 99123,
                    "login": "cookie-tester",
                    "name": "Cookie Tester",
                    "avatar_url": "https://avatars.githubusercontent.com/u/99123",
                },
            )

    monkeypatch.setattr("app.api.auth.httpx.AsyncClient", _FakeAsyncClient)
    try:
        state = create_oauth_state()
        cb = await client.get(
            f"/api/auth/github/callback?code=fake-code&state={state}",
            follow_redirects=False,
        )
        assert cb.status_code == 302
        assert cb.headers["location"] == "http://localhost:5173/auth/callback"
        assert "#token=" not in cb.headers["location"]

        set_cookie = cb.headers.get("set-cookie", "")
        assert f"{SESSION_COOKIE_NAME}=" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie.lower() or "samesite=lax" in set_cookie.lower()

        me_cookie = await client.get("/api/auth/me")
        assert me_cookie.status_code == 200
        assert me_cookie.json()["authenticated"] is True
        assert me_cookie.json()["user"]["login"] == "cookie-tester"

        # Bearer fallback remains supported for API clients and tests
        jwt_val = cb.cookies.get(SESSION_COOKIE_NAME)
        assert jwt_val
        logout_resp = await client.post("/api/auth/logout")
        assert logout_resp.status_code == 200
        assert logout_resp.json() == {"ok": True}

        me_after_logout = await client.get("/api/auth/me")
        assert me_after_logout.json()["authenticated"] is False

        me_bearer = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {jwt_val}"},
        )
        assert me_bearer.json()["authenticated"] is True
    finally:
        get_settings.cache_clear()


async def test_analyze_rate_limit_standard_and_force(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.repos.enqueue_sync_job", AsyncMock())
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    get_settings.cache_clear()

    try:
        # Standard tier default: 5 requests/minute per IP (honoring X-Forwarded-For when enabled)
        for _ in range(5):
            resp = await client.post(
                "/api/repos/analyze",
                json={"repo": "demo-org/active-example"},
                headers={"X-Forwarded-For": "203.0.113.10"},
            )
            assert resp.status_code == 200

        blocked = await client.post(
            "/api/repos/analyze",
            json={"repo": "demo-org/active-example"},
            headers={"X-Forwarded-For": "203.0.113.10"},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1

        # Different IP is independent; force=true has stricter limit (2/min)
        for _ in range(2):
            resp = await client.post(
                "/api/repos/analyze",
                json={"repo": "demo-org/active-example", "force": True},
                headers={"X-Forwarded-For": "203.0.113.11"},
            )
            assert resp.status_code == 200

        blocked_force = await client.post(
            "/api/repos/analyze",
            json={"repo": "demo-org/active-example", "force": True},
            headers={"X-Forwarded-For": "203.0.113.11"},
        )
        assert blocked_force.status_code == 429
        assert int(blocked_force.headers["Retry-After"]) >= 1
    finally:
        get_settings.cache_clear()


async def test_proxy_headers_ignored_by_default_and_honored_when_enabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from app.core.rate_limit import extract_client_ip

    fake_req = SimpleNamespace(
        headers={"x-forwarded-for": "198.51.100.42, 10.0.0.1"},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    get_settings.cache_clear()
    try:
        assert get_settings().trust_proxy_headers is False
        assert extract_client_ip(fake_req) == "127.0.0.1"  # type: ignore[arg-type]

        monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
        get_settings.cache_clear()
        assert get_settings().trust_proxy_headers is True
        assert extract_client_ip(fake_req) == "198.51.100.42"  # type: ignore[arg-type]
    finally:
        get_settings.cache_clear()


async def test_spoofed_rotating_xff_cannot_bypass_rate_limit_by_default(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.repos.enqueue_sync_job", AsyncMock())
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)
    get_settings.cache_clear()

    try:
        for i in range(5):
            resp = await client.post(
                "/api/repos/analyze",
                json={"repo": "demo-org/active-example"},
                headers={"X-Forwarded-For": f"198.51.100.{i + 1}"},
            )
            assert resp.status_code == 200

        spoofed_sixth = await client.post(
            "/api/repos/analyze",
            json={"repo": "demo-org/active-example"},
            headers={"X-Forwarded-For": "198.51.100.99"},
        )
        assert spoofed_sixth.status_code == 429
        assert int(spoofed_sixth.headers["Retry-After"]) >= 1
    finally:
        get_settings.cache_clear()


async def test_analyze_rejects_when_concurrent_job_cap_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_rate_limiter()
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        for i in range(10):
            session.add(
                SyncJob(
                    repo_full_name=f"org/queued-{i}",
                    status="queued" if i % 2 == 0 else "running",
                    stage="Running",
                    progress_pct=10,
                )
            )
        await session.commit()

    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr("app.api.repos.enqueue_sync_job", AsyncMock())
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            resp = await ac.post(
                "/api/repos/analyze",
                json={"repo": "someone/new-repo"},
                headers={"X-Forwarded-For": "203.0.113.77"},
            )
        assert resp.status_code == 429
        assert resp.headers["Retry-After"] == "30"
    finally:
        app.dependency_overrides.clear()
        reset_rate_limiter()
        await engine.dispose()


async def test_enqueue_sync_job_logs_redis_failure_on_fallback(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.worker import main as worker_main

    monkeypatch.setenv("USE_ARQ_WORKER", "true")
    get_settings.cache_clear()

    async def failing_create_pool(*args, **kwargs):
        raise RuntimeError("redis connection refused")

    monkeypatch.setattr(worker_main, "create_pool", failing_create_pool)
    monkeypatch.setattr(worker_main, "run_repository_sync", AsyncMock())

    try:
        with caplog.at_level(logging.ERROR):
            await worker_main.enqueue_sync_job(42)
        assert "Failed to enqueue sync job 42 to ARQ/Redis" in caplog.text
        if worker_main._background_tasks:
            await list(worker_main._background_tasks)[0]
    finally:
        get_settings.cache_clear()
