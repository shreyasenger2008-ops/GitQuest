"""Tests for the async repository sync worker, mocked GitHub client, and webhook routes."""

import hashlib
import hmac
import json
from collections.abc import AsyncGenerator
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import patch

import pytest
from httpx import ASGITransport, AsyncClient, MockTransport, Request, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.analytics.normalizer import _issue_has_linked_pr, normalize_sync_payload
from app.analytics.scoring import compute_health_assessment
from app.core.config import Settings, get_settings
from app.core.security import create_oauth_state, verify_oauth_state
from app.db.models import (
    Contributor,
    Issue,
    PRReview,
    PullRequest,
    RepoContributor,
    Repository,
    SyncJob,
)
from app.db.seed import seed_demo_repositories_if_empty
from app.db.session import Base, get_db
from app.github.client import GitHubAPIError, GitHubClient
from app.main import app
from app.worker import sync_service


class _MockGitHubClient:
    """Deterministic async mock replacing GitHubClient in sync worker tests."""

    def __init__(self, access_token: str | None = None) -> None:
        self.access_token = access_token
        self.has_graphql_timing = bool(access_token)
        self.last_sync_truncated = False

    async def __aenter__(self) -> "_MockGitHubClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def fetch_repo_bundle(self, owner: str, name: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        return {
            "repo": {
                "id": 777001,
                "name": name,
                "full_name": f"{owner}/{name}",
                "owner": {"login": owner},
                "html_url": f"https://github.com/{owner}/{name}",
                "description": "Mocked OSS repo for worker pipeline test",
                "default_branch": "main",
                "license": {"spdx_id": "MIT"},
                "topics": ["python", "testing"],
                "stargazers_count": 1200,
                "forks_count": 150,
                "open_issues_count": 18,
                "subscribers_count": 40,
                "language": "Python",
            },
            "languages": {"Python": 85000, "TypeScript": 15000},
            "latest_release": {
                "tag_name": "v1.2.0",
                "published_at": (now - timedelta(days=7)).isoformat(),
            },
            "commit_activity": [
                {"week": int((now - timedelta(days=(11 - i) * 7)).timestamp()), "total": 10}
                for i in range(12)
            ],
            "contributors": [
                {"id": 101, "login": "core-maintainer", "avatar_url": "https://ex/1", "contributions": 45},
                {"id": 102, "login": "dependabot[bot]", "avatar_url": "https://ex/bot", "contributions": 20},
            ],
        }

    async def fetch_pull_requests(
        self, owner: str, name: str, since_dt: datetime, max_items: int = 300
    ) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        return [
            {
                "number": 11,
                "title": "feat: Community improvement",
                "url": f"https://github.com/{owner}/{name}/pull/11",
                "state": "MERGED",
                "authorAssociation": "FIRST_TIME_CONTRIBUTOR",
                "additions": 40,
                "deletions": 10,
                "changedFiles": 2,
                "createdAt": (now - timedelta(days=5)).isoformat(),
                "mergedAt": (now - timedelta(days=4)).isoformat(),
                "closedAt": (now - timedelta(days=4)).isoformat(),
                "author": {"login": "oss-newcomer", "avatarUrl": "https://ex/new"},
                "reviews": {
                    "nodes": [
                        {
                            "state": "APPROVED",
                            "submittedAt": (now - timedelta(days=4, hours=18)).isoformat(),
                            "author": {"login": "core-maintainer", "avatarUrl": "https://ex/1"},
                        }
                    ]
                },
                "comments": {"nodes": []},
            },
            {
                "number": 12,
                "title": "chore(deps): bump pytest",
                "url": f"https://github.com/{owner}/{name}/pull/12",
                "state": "MERGED",
                "authorAssociation": "CONTRIBUTOR",
                "additions": 2,
                "deletions": 2,
                "changedFiles": 1,
                "createdAt": (now - timedelta(days=3)).isoformat(),
                "mergedAt": (now - timedelta(days=3)).isoformat(),
                "closedAt": (now - timedelta(days=3)).isoformat(),
                "author": {"login": "dependabot[bot]", "avatarUrl": "https://ex/bot"},
                "reviews": {"nodes": []},
                "comments": {"nodes": []},
            },
        ]

    async def fetch_issues(
        self, owner: str, name: str, since_dt: datetime, max_items: int = 250
    ) -> list[dict[str, Any]]:
        now = datetime.now(timezone.utc)
        return [
            {
                "number": 5,
                "title": "Add CLI flag documentation",
                "url": f"https://github.com/{owner}/{name}/issues/5",
                "state": "OPEN",
                "createdAt": (now - timedelta(days=6)).isoformat(),
                "closedAt": None,
                "author": {"login": "oss-newcomer", "avatarUrl": "https://ex/new"},
                "labels": {"nodes": [{"name": "good first issue"}]},
                "comments": {
                    "totalCount": 1,
                    "nodes": [
                        {
                            "createdAt": (now - timedelta(days=5, hours=20)).isoformat(),
                            "author": {"login": "core-maintainer"},
                        }
                    ],
                },
            }
        ]


class _FailingGitHubClient(_MockGitHubClient):
    async def fetch_repo_bundle(self, owner: str, name: str) -> dict[str, Any]:
        raise GitHubAPIError("Repository not found on GitHub.", status_code=404)


async def test_sync_worker_full_pipeline_and_bot_filtering() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        job = SyncJob(repo_full_name="demo-org/mock-repo", status="queued", stage="Queued")
        session.add(job)
        await session.commit()
        await session.refresh(job)
        job_id = job.id

    with (
        patch.object(sync_service, "AsyncSessionLocal", session_maker),
        patch.object(sync_service, "GitHubClient", _MockGitHubClient),
    ):
        await sync_service.run_repository_sync(job_id, override_token="test-token")

    async with session_maker() as session:
        finished_job = await session.get(SyncJob, job_id)
        assert finished_job is not None
        assert finished_job.status == "completed"
        assert finished_job.progress_pct == 100

        repo_res = await session.execute(
            select(Repository).where(Repository.full_name == "demo-org/mock-repo")
        )
        repo = repo_res.scalar_one()
        assert repo.health_score > 0
        assert repo.is_demo is False
        # Bot PR #12 must be excluded from external_prs_total (only PR #11 counts)
        assert repo.oss_metrics_json["external_prs_total"] == 1
        assert repo.oss_metrics_json["starter_issues_open"] == 1
        assert repo.ai_summary is not None

        bot_res = await session.execute(
            select(Contributor).where(Contributor.login == "dependabot[bot]")
        )
        assert bot_res.scalar_one().is_bot is True

        reviews_res = await session.execute(select(PRReview))
        assert len(reviews_res.scalars().all()) == 1

    await engine.dispose()


async def test_sync_worker_records_github_error() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with session_maker() as session:
        job = SyncJob(repo_full_name="missing/repo", status="queued", stage="Queued")
        session.add(job)
        await session.commit()
        await session.refresh(job)
        job_id = job.id

    with (
        patch.object(sync_service, "AsyncSessionLocal", session_maker),
        patch.object(sync_service, "GitHubClient", _FailingGitHubClient),
    ):
        await sync_service.run_repository_sync(job_id)

    async with session_maker() as session:
        failed_job = await session.get(SyncJob, job_id)
        assert failed_job is not None
        assert failed_job.status == "failed"
        assert "Repository not found" in (failed_job.error_message or "")

    await engine.dispose()


@pytest.fixture
async def webhook_client() -> AsyncGenerator[AsyncClient, None]:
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


async def test_capabilities_and_signed_webhook(webhook_client: AsyncClient) -> None:
    cap_resp = await webhook_client.get("/api/system/capabilities")
    assert cap_resp.status_code == 200
    caps = cap_resp.json()
    assert "database_backend" in caps
    assert "worker_mode" in caps

    settings = get_settings()
    old_secret = settings.github_webhook_secret
    settings.github_webhook_secret = "super-secret-webhook-key"
    try:
        payload = json.dumps({"repository": {"full_name": "demo-org/active-example"}}).encode("utf-8")
        bad_resp = await webhook_client.post(
            "/api/webhooks/github",
            content=payload,
            headers={
                "X-GitHub-Event": "pull_request",
                "X-Hub-Signature-256": "sha256=deadbeef",
            },
        )
        assert bad_resp.status_code == 401

        sig = "sha256=" + hmac.new(b"super-secret-webhook-key", payload, hashlib.sha256).hexdigest()
        with patch("app.api.repos.enqueue_sync_job") as mock_enqueue:
            good_resp = await webhook_client.post(
                "/api/webhooks/github",
                content=payload,
                headers={
                    "X-GitHub-Event": "pull_request",
                    "X-Hub-Signature-256": sig,
                },
            )
        assert good_resp.status_code == 200
        body = good_resp.json()
        assert body["accepted"] is True
        assert body["full_name"] == "demo-org/active-example"
        mock_enqueue.assert_called_once()
    finally:
        settings.github_webhook_secret = old_secret


async def test_security_hardening_guards(webhook_client: AsyncClient) -> None:
    # 1. Unsigned webhook endpoint must reject requests when secret is not configured
    settings = get_settings()
    old_secret = settings.github_webhook_secret
    settings.github_webhook_secret = ""
    try:
        resp = await webhook_client.post(
            "/api/webhooks/github",
            json={"repository": {"full_name": "demo-org/active-example"}},
        )
        assert resp.status_code == 503
    finally:
        settings.github_webhook_secret = old_secret

    # 2. OAuth state token verification
    state = create_oauth_state()
    assert verify_oauth_state(state) is True
    assert verify_oauth_state("tampered-state") is False
    assert verify_oauth_state(None) is False

    # 3. Security headers on API responses
    health = await webhook_client.get("/health")
    assert health.headers.get("x-content-type-options") == "nosniff"
    assert health.headers.get("x-frame-options") == "DENY"

    # 4. Production settings require strong APP_SECRET_KEY
    with pytest.raises(ValueError):
        Settings(environment="production", app_secret_key="short")


async def test_failed_sync_preserves_snapshot_and_repeat_sync_has_no_duplicates() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def create_job() -> int:
        async with session_maker() as s:
            j = SyncJob(repo_full_name="demo-org/mock-repo", status="queued", stage="Queued")
            s.add(j)
            await s.commit()
            await s.refresh(j)
            return j.id

    with (
        patch.object(sync_service, "AsyncSessionLocal", session_maker),
        patch.object(sync_service, "GitHubClient", _MockGitHubClient),
    ):
        job1_id = await create_job()
        await sync_service.run_repository_sync(job1_id, override_token="test-token")
        job2_id = await create_job()
        await sync_service.run_repository_sync(job2_id, override_token="test-token")

    async with session_maker() as s:
        assert (await s.execute(select(func.count(PullRequest.id)))).scalar() == 2
        assert (await s.execute(select(func.count(PRReview.id)))).scalar() == 1
        assert (await s.execute(select(func.count(Issue.id)))).scalar() == 1
        assert (await s.execute(select(func.count(RepoContributor.id)))).scalar() == 3

    async def failing_persist(*args: Any, **kwargs: Any) -> int:
        raise RuntimeError("Simulated DB failure during snapshot replacement")

    job3_id = await create_job()
    with (
        patch.object(sync_service, "AsyncSessionLocal", session_maker),
        patch.object(sync_service, "GitHubClient", _MockGitHubClient),
        patch.object(sync_service, "persist_repository_snapshot", failing_persist),
    ):
        await sync_service.run_repository_sync(job3_id, override_token="test-token")

    async with session_maker() as s:
        job3 = await s.get(SyncJob, job3_id)
        assert job3 is not None
        assert job3.status == "failed"
        assert (await s.execute(select(func.count(PullRequest.id)))).scalar() == 2
        assert (await s.execute(select(func.count(PRReview.id)))).scalar() == 1
        assert (await s.execute(select(func.count(Issue.id)))).scalar() == 1
        assert (await s.execute(select(func.count(RepoContributor.id)))).scalar() == 3

    await engine.dispose()


def test_normalizer_maintainer_classification_signals() -> None:
    now = datetime.now(timezone.utc)
    bundle = {
        "repo": {
            "id": 99,
            "name": "sample",
            "full_name": "org-owner/sample",
            "owner": {"login": "org-owner"},
            "html_url": "https://github.com/org-owner/sample",
        },
        "contributors": [
            {"id": 1, "login": "historical-legend", "contributions": 500},
            {"id": 2, "login": "org-owner", "contributions": 20},
        ],
    }
    raw_prs = [
        {
            "number": 1,
            "title": "External PR fixes #10",
            "url": "https://github.com/org-owner/sample/pull/1",
            "state": "OPEN",
            "authorAssociation": "FIRST_TIME_CONTRIBUTOR",
            "createdAt": (now - timedelta(days=2)).isoformat(),
            "author": {"login": "newcomer"},
            "reviews": {
                "nodes": [
                    {
                        "state": "COMMENTED",
                        "submittedAt": (now - timedelta(days=1)).isoformat(),
                        "author": {"login": "active-reviewer"},
                    },
                    {
                        "state": "APPROVED",
                        "submittedAt": now.isoformat(),
                        "author": {"login": "active-reviewer"},
                    },
                ]
            },
            "comments": {"nodes": []},
        },
        {
            "number": 2,
            "title": "Core member PR",
            "url": "https://github.com/org-owner/sample/pull/2",
            "state": "MERGED",
            "authorAssociation": "MEMBER",
            "createdAt": (now - timedelta(days=4)).isoformat(),
            "mergedAt": (now - timedelta(days=3)).isoformat(),
            "author": {"login": "core-member"},
            "reviews": {"nodes": []},
            "comments": {"nodes": []},
        },
    ]
    raw_issues = [
        {
            "number": 10,
            "title": "Linked issue",
            "url": "https://github.com/org-owner/sample/issues/10",
            "state": "OPEN",
            "createdAt": (now - timedelta(days=5)).isoformat(),
            "author": {"login": "newcomer"},
            "labels": {"nodes": [{"name": "good first issue"}]},
            "assignees": {"totalCount": 1},
            "comments": {"totalCount": 0, "nodes": []},
            "timelineItems": {"nodes": []},
        }
    ]

    norm = normalize_sync_payload(
        bundle=bundle,
        raw_prs=raw_prs,
        raw_issues=raw_issues,
        has_graphql_timing=True,
        was_truncated=False,
        now=now,
    )

    hist = norm.contributors["historical-legend"]
    assert hist.role == "historical_committer"
    assert hist.role_confidence == "low"

    rev = norm.contributors["active-reviewer"]
    assert rev.role == "maintainer"
    assert rev.role_method == "review_activity"
    assert rev.role_confidence == "medium"

    mem = norm.contributors["core-member"]
    assert mem.role == "maintainer"
    assert mem.role_method == "github_association"
    assert mem.role_confidence == "high"

    owner = norm.contributors["org-owner"]
    assert owner.role == "maintainer"
    assert owner.role_method == "repo_owner"

    assert norm.issues[0].assignees_count == 1
    assert norm.issues[0].has_linked_pr is True


async def test_github_client_pagination_and_rate_limit() -> None:
    now = datetime.now(timezone.utc)
    call_count = 0

    def handler(request: Request) -> Response:
        nonlocal call_count
        call_count += 1
        if request.url.path == "/graphql":
            body = json.loads(request.content.decode("utf-8"))
            cursor = body["variables"]["cursor"]
            if cursor is None:
                return Response(
                    200,
                    headers={"X-RateLimit-Remaining": "4900"},
                    json={
                        "data": {
                            "repository": {
                                "pullRequests": {
                                    "pageInfo": {"hasNextPage": True, "endCursor": "c2"},
                                    "nodes": [
                                        {
                                            "number": 2,
                                            "title": "PR 2",
                                            "url": "https://ex/2",
                                            "state": "OPEN",
                                            "authorAssociation": "NONE",
                                            "createdAt": now.isoformat(),
                                            "author": {"login": "u2"},
                                            "reviews": {"nodes": []},
                                            "comments": {"nodes": []},
                                        }
                                    ],
                                }
                            }
                        }
                    },
                )
            return Response(
                200,
                headers={"X-RateLimit-Remaining": "10"},
                json={
                    "data": {
                        "repository": {
                            "pullRequests": {
                                "pageInfo": {"hasNextPage": True, "endCursor": "c3"},
                                "nodes": [
                                    {
                                        "number": 1,
                                        "title": "PR 1",
                                        "url": "https://ex/1",
                                        "state": "OPEN",
                                        "authorAssociation": "NONE",
                                        "createdAt": now.isoformat(),
                                        "author": {"login": "u1"},
                                        "reviews": {"nodes": []},
                                        "comments": {"nodes": []},
                                    }
                                ],
                            }
                        }
                    }
                },
            )
        return Response(
            429,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1797400000"},
            json={"message": "API rate limit exceeded"},
        )

    async with GitHubClient(access_token="tok") as gh:
        await gh._client.aclose()
        from httpx import AsyncClient as HttpxClient

        gh._client = HttpxClient(transport=MockTransport(handler))
        prs = await gh.fetch_pull_requests("o", "r", now - timedelta(days=30), max_items=50)
        assert len(prs) == 2
        assert call_count == 2
        assert gh.last_sync_truncated is True

        with pytest.raises(GitHubAPIError) as exc_info:
            await gh.get_rest("/repos/o/r")
        assert exc_info.value.status_code == 429
        assert "Resets at" in str(exc_info.value)


async def test_github_client_follows_301_moved_repo_redirect() -> None:
    def handler(request: Request) -> Response:
        if request.url.path == "/repos/old-org/moved-repo":
            return Response(
                301,
                headers={"Location": "https://api.github.com/repos/new-org/moved-repo"},
                json={"message": "Moved Permanently"},
            )
        if request.url.path == "/repos/new-org/moved-repo":
            return Response(200, json={"full_name": "new-org/moved-repo", "owner": {"login": "new-org"}})
        return Response(404, json={"message": "Not Found"})

    async with GitHubClient(access_token="tok") as gh:
        await gh._client.aclose()
        from httpx import AsyncClient as HttpxClient

        gh._client = HttpxClient(transport=MockTransport(handler), follow_redirects=True)
        data = await gh.get_rest("/repos/old-org/moved-repo")
        assert data["full_name"] == "new-org/moved-repo"


def test_maintainer_response_vs_human_response_separation() -> None:
    """Contributor B commenting early must not mask a 2-day maintainer response delay."""
    now = datetime.now(timezone.utc)
    pr_created = now - timedelta(days=5)
    human_comment_at = pr_created + timedelta(hours=1)
    maintainer_review_at = pr_created + timedelta(hours=48)

    bundle = {
        "repo": {
            "id": 200,
            "name": "resp-test",
            "full_name": "org/resp-test",
            "owner": {"login": "org"},
            "html_url": "https://github.com/org/resp-test",
        },
        "contributors": [],
    }
    raw_prs = [
        {
            "number": 7,
            "title": "External feature",
            "url": "https://github.com/org/resp-test/pull/7",
            "state": "OPEN",
            "authorAssociation": "FIRST_TIME_CONTRIBUTOR",
            "createdAt": pr_created.isoformat(),
            "author": {"login": "contrib-a"},
            "comments": {
                "nodes": [
                    {
                        "createdAt": human_comment_at.isoformat(),
                        "authorAssociation": "NONE",
                        "author": {"login": "contrib-b"},
                    }
                ]
            },
            "reviews": {
                "nodes": [
                    {
                        "state": "COMMENTED",
                        "submittedAt": maintainer_review_at.isoformat(),
                        "authorAssociation": "MEMBER",
                        "author": {"login": "real-maintainer"},
                    }
                ]
            },
        }
    ]

    norm = normalize_sync_payload(
        bundle=bundle,
        raw_prs=raw_prs,
        raw_issues=[],
        has_graphql_timing=True,
        was_truncated=False,
        now=now,
    )
    npr = norm.pull_requests[0]
    assert npr.first_response_at == human_comment_at
    assert npr.first_maintainer_response_at == maintainer_review_at

    assessment = compute_health_assessment(
        prs=norm.pr_records,
        issues=[],
        rollups=[],
        contributor_weights=[10],
        latest_release_at=now - timedelta(days=2),
        maintainer_weights=[10],
        has_graphql_timing=True,
        now=now,
    )
    oss = assessment["oss_metrics"]
    assert oss["median_external_response_hours"] == 1.0
    assert oss["median_external_maintainer_response_hours"] == 48.0
    assert oss["external_maintainer_response_sample_n"] == 1


def test_issue_linked_pr_detection_cases() -> None:
    empty_refs: set[int] = set()

    # 1. ConnectedEvent with PullRequest subject -> True
    assert (
        _issue_has_linked_pr(
            {
                "number": 1,
                "timelineItems": {
                    "nodes": [
                        {
                            "__typename": "ConnectedEvent",
                            "subject": {"__typename": "PullRequest", "state": "OPEN"},
                        }
                    ]
                },
            },
            empty_refs,
        )
        is True
    )

    # 2. ConnectedEvent with non-PR subject -> False (guards against `or subj` bug)
    assert (
        _issue_has_linked_pr(
            {
                "number": 2,
                "timelineItems": {
                    "nodes": [
                        {
                            "__typename": "ConnectedEvent",
                            "subject": {"__typename": "Issue", "state": "OPEN"},
                        }
                    ]
                },
            },
            empty_refs,
        )
        is False
    )

    # 3. CrossReferencedEvent with OPEN PullRequest -> True
    assert (
        _issue_has_linked_pr(
            {
                "number": 3,
                "timelineItems": {
                    "nodes": [
                        {
                            "__typename": "CrossReferencedEvent",
                            "source": {"__typename": "PullRequest", "state": "OPEN"},
                        }
                    ]
                },
            },
            empty_refs,
        )
        is True
    )

    # 4. CrossReferencedEvent with CLOSED (unmerged) PullRequest -> False
    assert (
        _issue_has_linked_pr(
            {
                "number": 4,
                "timelineItems": {
                    "nodes": [
                        {
                            "__typename": "CrossReferencedEvent",
                            "source": {"__typename": "PullRequest", "state": "CLOSED"},
                        }
                    ]
                },
            },
            empty_refs,
        )
        is False
    )
