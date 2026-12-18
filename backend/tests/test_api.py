"""FastAPI endpoint integration tests using isolated in-memory SQLite."""

from collections.abc import AsyncGenerator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.rate_limit import reset_rate_limiter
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
    await engine.dispose()


async def test_health_and_seeded_repos_list_and_filters(client: AsyncClient) -> None:
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    repos_resp = await client.get("/api/repos")
    assert repos_resp.status_code == 200
    body = repos_resp.json()
    repos = body["repositories"]
    assert body["total"] == 4
    assert body["limit"] == 24
    assert body["offset"] == 0
    assert len(repos) == 4
    assert all(r["is_demo"] is True for r in repos)
    assert {r["full_name"] for r in repos} == {
        "demo-org/active-example",
        "demo-org/stable-example",
        "demo-org/at-risk-example",
        "demo-org/abandoned-example",
    }
    statuses = {r["activity_status"] for r in repos}
    assert statuses == {"active", "stable", "at_risk", "abandoned"}
    assert "Python" in body["available_languages"]

    page1 = await client.get("/api/repos?limit=2&offset=0&sort=stars")
    assert page1.status_code == 200
    p1 = page1.json()
    assert p1["total"] == 4
    assert p1["limit"] == 2
    assert p1["offset"] == 0
    assert len(p1["repositories"]) == 2

    page2 = await client.get("/api/repos?limit=2&offset=2&sort=stars")
    assert page2.status_code == 200
    p2 = page2.json()
    assert p2["total"] == 4
    assert len(p2["repositories"]) == 2
    assert {r["id"] for r in p1["repositories"]}.isdisjoint({r["id"] for r in p2["repositories"]})

    q_resp = await client.get("/api/repos?q=abandoned")
    assert q_resp.status_code == 200
    assert q_resp.json()["total"] == 1
    assert q_resp.json()["repositories"][0]["full_name"] == "demo-org/abandoned-example"

    fast_resp = await client.get("/api/repos?sort=response_time")
    assert fast_resp.status_code == 200
    assert len(fast_resp.json()["repositories"]) == 4

    at_risk_resp = await client.get("/api/repos?status=at_risk")
    assert at_risk_resp.status_code == 200
    assert len(at_risk_resp.json()["repositories"]) == 1

    py_resp = await client.get("/api/repos?language=Python&min_health=70&sort=stars")
    assert py_resp.status_code == 200
    assert py_resp.json()["repositories"][0]["full_name"] == "demo-org/active-example"


async def test_repo_overview_quests_network_and_compare(client: AsyncClient) -> None:
    ov = await client.get("/api/repos/demo-org/active-example/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["repository"]["full_name"] == "demo-org/active-example"
    assert ov_data["repository"]["is_demo"] is True
    assert len(ov_data["health_breakdown"]) == 5
    assert "confidence" in ov_data["health_breakdown"]["maintenance_cadence"]
    assert "explanation" in ov_data["health_breakdown"]["maintenance_cadence"]
    assert len(ov_data["weekly_rollups"]) >= 50

    quests = await client.get("/api/repos/demo-org/active-example/quests")
    assert quests.status_code == 200
    q_data = quests.json()
    assert len(q_data["starter_issues"]) >= 1
    assert "difficulty" in q_data["starter_issues"][0]
    assert "opportunity_score" in q_data["starter_issues"][0]

    network = await client.get("/api/repos/demo-org/active-example/network")
    assert network.status_code == 200
    net_data = network.json()
    assert len(net_data["nodes"]) > 0
    assert len(net_data["links"]) > 0

    cmp_resp = await client.get("/api/compare?repos=demo-org/active-example,demo-org/stable-example")
    assert cmp_resp.status_code == 200
    assert len(cmp_resp.json()["repositories"]) == 2


async def test_analyze_returns_cached_for_fresh_repo(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/repos/analyze", json={"repo": "https://github.com/demo-org/active-example"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["cached"] is True
    assert body["full_name"] == "demo-org/active-example"


async def test_analyze_rejects_invalid_slug(client: AsyncClient) -> None:
    resp = await client.post("/api/repos/analyze", json={"repo": "not-a-valid-repo"})
    assert resp.status_code == 422
