"""FastAPI endpoint integration tests using isolated in-memory SQLite."""

from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.seed import seed_demo_repositories_if_empty
from app.db.session import Base, get_db
from app.main import app


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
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
    await engine.dispose()


async def test_health_and_seeded_repos_list_and_filters(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    repos_resp = await client.get("/api/repos")
    assert repos_resp.status_code == 200
    body = repos_resp.json()
    repos = body["repositories"]
    assert len(repos) == 5
    statuses = {r["activity_status"] for r in repos}
    assert {"active", "stable", "at_risk", "abandoned"} <= statuses
    assert "Python" in body["available_languages"]

    # Filter by status=at_risk and language=Python
    at_risk_resp = await client.get("/api/repos?status=at_risk")
    assert at_risk_resp.status_code == 200
    assert len(at_risk_resp.json()["repositories"]) == 1

    py_resp = await client.get("/api/repos?language=Python&min_health=70&sort=stars")
    assert py_resp.status_code == 200
    assert py_resp.json()["repositories"][0]["full_name"] == "fastapi/fastapi"


async def test_repo_overview_quests_network_and_compare(client: AsyncClient) -> None:
    ov = await client.get("/api/repos/fastapi/fastapi/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["repository"]["full_name"] == "fastapi/fastapi"
    assert len(ov_data["health_breakdown"]) == 5
    assert "confidence" in ov_data["health_breakdown"]["maintenance_cadence"]
    assert "explanation" in ov_data["health_breakdown"]["maintenance_cadence"]
    assert len(ov_data["weekly_rollups"]) >= 50

    quests = await client.get("/api/repos/fastapi/fastapi/quests")
    assert quests.status_code == 200
    q_data = quests.json()
    assert len(q_data["starter_issues"]) >= 1
    assert "difficulty" in q_data["starter_issues"][0]
    assert "opportunity_score" in q_data["starter_issues"][0]

    network = await client.get("/api/repos/fastapi/fastapi/network")
    assert network.status_code == 200
    net_data = network.json()
    assert len(net_data["nodes"]) > 0
    assert len(net_data["links"]) > 0

    cmp_resp = await client.get("/api/compare?repos=fastapi/fastapi,vitejs/vite")
    assert cmp_resp.status_code == 200
    assert len(cmp_resp.json()["repositories"]) == 2


async def test_analyze_returns_cached_for_fresh_repo(client: AsyncClient) -> None:
    resp = await client.post("/api/repos/analyze", json={"repo": "https://github.com/fastapi/fastapi"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["cached"] is True
    assert body["full_name"] == "fastapi/fastapi"


async def test_analyze_rejects_invalid_slug(client: AsyncClient) -> None:
    resp = await client.post("/api/repos/analyze", json={"repo": "not-a-valid-repo"})
    assert resp.status_code == 422
