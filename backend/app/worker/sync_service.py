"""Repository ingestion pipeline: Data Collection -> Normalisation -> Analytics -> Atomic Persistence."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.ai_summary import generate_repo_brief
from app.analytics.normalizer import NormalizedSyncBundle, normalize_sync_payload
from app.analytics.scoring import build_weekly_rollups, compute_health_assessment
from app.core.config import get_settings
from app.core.security import decrypt_token
from app.db.models import (
    Contributor,
    Issue,
    PRReview,
    PullRequest,
    RepoContributor,
    Repository,
    SyncJob,
    User,
    WeeklyActivityRollup,
)
from app.db.session import AsyncSessionLocal
from app.github.client import GitHubAPIError, GitHubClient

logger = logging.getLogger(__name__)


async def _update_job_status(
    job_id: int,
    *,
    status: str | None = None,
    stage: str | None = None,
    progress_pct: int | None = None,
    error_message: str | None = None,
    repository_id: int | None = None,
    started: bool = False,
    finished: bool = False,
) -> None:
    """Update SyncJob progress in an isolated transaction so snapshot state is never coupled."""
    async with AsyncSessionLocal() as session:
        async with session.begin():
            job = await session.get(SyncJob, job_id)
            if not job:
                return
            if started and job.started_at is None:
                job.started_at = datetime.now(timezone.utc)
            if status is not None:
                job.status = status
            if stage is not None:
                job.stage = stage
            if progress_pct is not None:
                job.progress_pct = progress_pct
            if error_message is not None:
                job.error_message = error_message
            if repository_id is not None:
                job.repository_id = repository_id
            if finished:
                job.finished_at = datetime.now(timezone.utc)


async def _get_or_create_contributor(
    session: AsyncSession,
    cache: dict[str, Contributor],
    login: str,
    avatar_url: str | None = None,
    github_id: int | None = None,
    is_bot: bool = False,
) -> Contributor:
    key = login.lower()
    if key in cache:
        return cache[key]
    res = await session.execute(select(Contributor).where(Contributor.login == login))
    existing = res.scalar_one_or_none()
    if existing:
        if avatar_url and not existing.avatar_url:
            existing.avatar_url = avatar_url
        if github_id and not existing.github_id:
            existing.github_id = github_id
        cache[key] = existing
        return existing

    contrib = Contributor(
        github_id=github_id,
        login=login,
        avatar_url=avatar_url,
        is_bot=is_bot,
    )
    session.add(contrib)
    await session.flush()
    cache[key] = contrib
    return contrib


async def compute_sync_analytics(normalized: NormalizedSyncBundle) -> tuple[list[dict[str, Any]], dict[str, Any], str]:
    """Compute rollups, calibrated health assessment, and onboarding brief purely in memory."""
    human_weights: list[int] = []
    maintainer_weights: list[int] = []
    review_counts: list[int] = []

    for nc in normalized.contributors.values():
        if nc.is_bot:
            continue
        weight = nc.prs_merged * 3 + nc.reviews_given * 2 + min(nc.commits_count, 50)
        if weight > 0:
            human_weights.append(weight)
            if nc.role == "maintainer":
                maintainer_weights.append(weight)
        if nc.reviews_given > 0:
            review_counts.append(nc.reviews_given)

    rollups = build_weekly_rollups(
        prs=normalized.pr_records,
        issues=normalized.issue_records,
        commit_weeks=normalized.commit_activity,
    )

    assessment = compute_health_assessment(
        prs=normalized.pr_records,
        issues=normalized.issue_records,
        rollups=rollups,
        contributor_weights=human_weights,
        latest_release_at=normalized.repo_meta.latest_release_at,
        maintainer_weights=maintainer_weights,
        review_counts=review_counts,
        open_issues_count=normalized.repo_meta.open_issues_count,
        has_graphql_timing=normalized.has_graphql_timing,
        was_truncated=normalized.was_truncated,
        is_archived=normalized.repo_meta.is_archived,
        pushed_at=normalized.repo_meta.pushed_at,
    )
    assessment["oss_metrics"]["evidence_links"] = normalized.evidence_links

    brief = await generate_repo_brief(
        full_name=normalized.repo_meta.full_name,
        primary_language=normalized.repo_meta.primary_language,
        assessment=assessment,
        recent_pr_titles=normalized.recent_merged_titles,
        starter_issue_titles=normalized.starter_issue_titles,
        evidence_links=normalized.evidence_links,
    )
    return rollups, assessment, brief


async def persist_repository_snapshot(
    normalized: NormalizedSyncBundle,
    rollups: list[dict[str, Any]],
    assessment: dict[str, Any],
    brief: str,
    sync_window_days: int,
) -> int:
    """Atomically replace the repository's analytical snapshot inside a single transaction.

    If any write fails, the transaction rolls back completely and preserves the
    previous successful snapshot.
    """
    meta = normalized.repo_meta
    async with AsyncSessionLocal() as session:
        async with session.begin():
            res = await session.execute(
                select(Repository).where(Repository.full_name == meta.full_name)
            )
            repo = res.scalar_one_or_none()
            if not repo:
                repo = Repository(
                    github_id=meta.github_id,
                    owner=meta.owner,
                    name=meta.name,
                    full_name=meta.full_name,
                    html_url=meta.html_url,
                )
                session.add(repo)

            repo.description = meta.description
            repo.default_branch = meta.default_branch
            repo.license_name = meta.license_name
            repo.topics_json = meta.topics
            repo.stars = meta.stars
            repo.forks = meta.forks
            repo.open_issues_count = meta.open_issues_count
            repo.watchers_count = meta.watchers_count
            repo.primary_language = meta.primary_language
            repo.languages_json = meta.languages
            repo.latest_release_tag = meta.latest_release_tag
            repo.latest_release_at = meta.latest_release_at
            repo.sync_window_days = sync_window_days
            repo.is_demo = False
            repo.health_score = assessment["health_score"]
            repo.health_breakdown_json = assessment["health_breakdown"]
            repo.oss_metrics_json = assessment["oss_metrics"]
            repo.activity_status = assessment["activity_status"]
            repo.bus_factor = assessment["bus_factor"]
            repo.ai_summary = brief
            repo.last_synced_at = datetime.now(timezone.utc)
            await session.flush()

            # Delete old child rows only after all new analytics succeeded
            pr_ids_subq = select(PullRequest.id).where(PullRequest.repository_id == repo.id)
            await session.execute(
                delete(PRReview).where(PRReview.pull_request_id.in_(pr_ids_subq))
            )
            await session.execute(
                delete(RepoContributor).where(RepoContributor.repository_id == repo.id)
            )
            await session.execute(
                delete(PullRequest).where(PullRequest.repository_id == repo.id)
            )
            await session.execute(delete(Issue).where(Issue.repository_id == repo.id))
            await session.execute(
                delete(WeeklyActivityRollup).where(
                    WeeklyActivityRollup.repository_id == repo.id
                )
            )
            await session.flush()

            contrib_cache: dict[str, Contributor] = {}
            for nc in normalized.contributors.values():
                c_obj = await _get_or_create_contributor(
                    session,
                    contrib_cache,
                    nc.login,
                    avatar_url=nc.avatar_url,
                    github_id=nc.github_id,
                    is_bot=nc.is_bot,
                )
                session.add(
                    RepoContributor(
                        repository_id=repo.id,
                        contributor_id=c_obj.id,
                        role=nc.role,
                        role_method=nc.role_method,
                        role_confidence=nc.role_confidence,
                        commits_count=nc.commits_count,
                        prs_opened=nc.prs_opened,
                        prs_merged=nc.prs_merged,
                        reviews_given=nc.reviews_given,
                        last_active_at=nc.last_active_at,
                    )
                )

            for npr in normalized.pull_requests:
                author_id = (
                    contrib_cache[npr.author_login.lower()].id
                    if npr.author_login and npr.author_login.lower() in contrib_cache
                    else None
                )
                pr_model = PullRequest(
                    repository_id=repo.id,
                    github_number=npr.github_number,
                    author_id=author_id,
                    author_association=npr.author_association,
                    is_external=npr.is_external,
                    state=npr.state,
                    title=npr.title,
                    html_url=npr.html_url,
                    additions=npr.additions,
                    deletions=npr.deletions,
                    changed_files=npr.changed_files,
                    created_at=npr.created_at,
                    first_response_at=npr.first_response_at,
                    first_maintainer_response_at=npr.first_maintainer_response_at,
                    merged_at=npr.merged_at,
                    closed_at=npr.closed_at,
                )
                session.add(pr_model)
                await session.flush()

                for rev in npr.reviews:
                    rev_c = contrib_cache.get(rev.reviewer_login.lower())
                    session.add(
                        PRReview(
                            pull_request_id=pr_model.id,
                            reviewer_id=rev_c.id if rev_c else None,
                            state=rev.state,
                            submitted_at=rev.submitted_at,
                        )
                    )

            for niss in normalized.issues:
                iss_author_id = (
                    contrib_cache[niss.author_login.lower()].id
                    if niss.author_login and niss.author_login.lower() in contrib_cache
                    else None
                )
                session.add(
                    Issue(
                        repository_id=repo.id,
                        github_number=niss.github_number,
                        author_id=iss_author_id,
                        state=niss.state,
                        title=niss.title,
                        html_url=niss.html_url,
                        labels_json=niss.labels,
                        comments_count=niss.comments_count,
                        assignees_count=niss.assignees_count,
                        has_linked_pr=niss.has_linked_pr,
                        maintainer_responded=niss.maintainer_responded,
                        is_starter_friendly=niss.is_starter_friendly,
                        created_at=niss.created_at,
                        first_response_at=niss.first_response_at,
                        first_maintainer_response_at=niss.first_maintainer_response_at,
                        closed_at=niss.closed_at,
                    )
                )

            for row in rollups:
                session.add(WeeklyActivityRollup(repository_id=repo.id, **row))

            return repo.id


async def run_repository_sync(job_id: int, override_token: str | None = None) -> None:
    """Orchestrate Collection -> Normalisation -> Analytics -> Atomic Persistence."""
    settings = get_settings()

    async with AsyncSessionLocal() as session:
        job = await session.get(SyncJob, job_id)
        if not job:
            return
        repo_full_name = job.repo_full_name
        user_id = job.requested_by_user_id

        token: str | None = override_token or None
        if not token and user_id:
            user = await session.get(User, user_id)
            if user and user.access_token_encrypted:
                token = decrypt_token(user.access_token_encrypted)

    await _update_job_status(
        job_id,
        started=True,
        status="running",
        stage="Fetching repository metadata",
        progress_pct=10,
    )

    owner, name = repo_full_name.split("/", 1)
    since_dt = datetime.now(timezone.utc) - timedelta(days=settings.sync_window_days)

    try:
        # 1. Data Collection (purely network -> memory)
        async with GitHubClient(access_token=token) as gh:
            bundle = await gh.fetch_repo_bundle(owner, name)
            repo_raw = bundle.get("repo") or {}
            if not isinstance(repo_raw.get("owner"), dict) or not repo_raw.get("name"):
                raise GitHubAPIError(
                    "Unexpected repository metadata returned by GitHub.",
                    status_code=502,
                )

            await _update_job_status(
                job_id,
                stage="Syncing pull requests & reviews",
                progress_pct=35,
            )
            raw_prs = await gh.fetch_pull_requests(
                repo_raw["owner"]["login"],
                repo_raw["name"],
                since_dt,
                max_items=settings.max_prs_per_sync,
            )

            await _update_job_status(
                job_id,
                stage="Syncing issues & starter quests",
                progress_pct=65,
            )
            raw_issues = await gh.fetch_issues(
                repo_raw["owner"]["login"],
                repo_raw["name"],
                since_dt,
                max_items=settings.max_issues_per_sync,
            )

            has_graphql_timing = gh.has_graphql_timing
            was_truncated = gh.last_sync_truncated

        await _update_job_status(
            job_id,
            stage="Normalizing & computing calibrated analytics",
            progress_pct=82,
        )

        # 2. Normalisation (pure domain dataclasses)
        normalized = normalize_sync_payload(
            bundle=bundle,
            raw_prs=raw_prs,
            raw_issues=raw_issues,
            has_graphql_timing=has_graphql_timing,
            was_truncated=was_truncated,
        )

        # 3. Analytics (pure scoring & rollups)
        rollups, assessment, brief = await compute_sync_analytics(normalized)

        # 4. Atomic Persistence (single transaction; rollback preserves prior snapshot)
        repo_id = await persist_repository_snapshot(
            normalized=normalized,
            rollups=rollups,
            assessment=assessment,
            brief=brief,
            sync_window_days=settings.sync_window_days,
        )

        await _update_job_status(
            job_id,
            repository_id=repo_id,
            status="completed",
            stage="Analysis complete",
            progress_pct=100,
            finished=True,
        )

    except GitHubAPIError as exc:
        await _update_job_status(
            job_id,
            status="failed",
            stage="GitHub API error",
            error_message=str(exc),
            finished=True,
        )
    except Exception:
        logger.exception("Unexpected sync error for job_id=%s repo=%s", job_id, repo_full_name)
        await _update_job_status(
            job_id,
            status="failed",
            stage="Unexpected sync error",
            error_message="An internal sync error occurred. Check server logs for details.",
            finished=True,
        )
