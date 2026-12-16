"""Repository ingestion pipeline: fetches GitHub data, normalizes records, and computes analytics."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.ai_summary import generate_repo_brief
from app.analytics.scoring import (
    IssueRecord,
    PRRecord,
    build_weekly_rollups,
    compute_health_assessment,
    is_bot_login,
    is_external_association,
    is_starter_friendly_labels,
)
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
from app.github.client import GitHubAPIError, GitHubClient, parse_gh_datetime

logger = logging.getLogger(__name__)


def _first_non_author_timestamp(
    items: list[dict[str, Any]],
    author_login: str | None,
    time_key: str,
) -> datetime | None:
    timestamps: list[datetime] = []
    for item in items:
        actor = (item.get("author") or {}).get("login")
        if actor and author_login and actor.lower() == author_login.lower():
            continue
        if is_bot_login(actor):
            continue
        ts = parse_gh_datetime(item.get(time_key))
        if ts:
            timestamps.append(ts)
    return min(timestamps) if timestamps else None


async def _get_or_create_contributor(
    session: AsyncSession,
    cache: dict[str, Contributor],
    login: str,
    avatar_url: str | None = None,
    github_id: int | None = None,
) -> Contributor:
    key = login.lower()
    if key in cache:
        return cache[key]
    res = await session.execute(select(Contributor).where(Contributor.login == login))
    existing = res.scalar_one_or_none()
    if existing:
        if avatar_url and not existing.avatar_url:
            existing.avatar_url = avatar_url
        cache[key] = existing
        return existing

    contrib = Contributor(
        github_id=github_id,
        login=login,
        avatar_url=avatar_url,
        is_bot=is_bot_login(login),
    )
    session.add(contrib)
    await session.flush()
    cache[key] = contrib
    return contrib


async def _update_job(
    session: AsyncSession,
    job: SyncJob,
    *,
    status: str | None = None,
    stage: str | None = None,
    progress_pct: int | None = None,
    error_message: str | None = None,
    repository_id: int | None = None,
    finished: bool = False,
) -> None:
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
    await session.commit()


async def run_repository_sync(job_id: int, override_token: str | None = None) -> None:
    """Execute full bounded sync and analytics computation for a SyncJob."""
    settings = get_settings()
    async with AsyncSessionLocal() as session:
        job = await session.get(SyncJob, job_id)
        if not job:
            return

        job.started_at = datetime.now(timezone.utc)
        await _update_job(
            session, job, status="running", stage="Fetching repository metadata", progress_pct=10
        )

        token: str | None = override_token or None
        if not token and job.requested_by_user_id:
            user = await session.get(User, job.requested_by_user_id)
            if user and user.access_token_encrypted:
                token = decrypt_token(user.access_token_encrypted)

        owner, name = job.repo_full_name.split("/", 1)
        since_dt = datetime.now(timezone.utc) - timedelta(days=settings.sync_window_days)

        try:
            async with GitHubClient(access_token=token) as gh:
                bundle = await gh.fetch_repo_bundle(owner, name)
                repo_meta = bundle["repo"]

                res = await session.execute(
                    select(Repository).where(Repository.full_name == repo_meta["full_name"])
                )
                repo = res.scalar_one_or_none()
                if not repo:
                    repo = Repository(
                        github_id=repo_meta["id"],
                        owner=repo_meta["owner"]["login"],
                        name=repo_meta["name"],
                        full_name=repo_meta["full_name"],
                        html_url=repo_meta["html_url"],
                    )
                    session.add(repo)

                repo.description = repo_meta.get("description")
                repo.default_branch = repo_meta.get("default_branch", "main")
                repo.license_name = (repo_meta.get("license") or {}).get("spdx_id")
                repo.topics_json = repo_meta.get("topics") or []
                repo.stars = int(repo_meta.get("stargazers_count", 0))
                repo.forks = int(repo_meta.get("forks_count", 0))
                repo.open_issues_count = int(repo_meta.get("open_issues_count", 0))
                repo.watchers_count = int(repo_meta.get("subscribers_count", 0))
                repo.primary_language = repo_meta.get("language")
                repo.languages_json = bundle["languages"]
                latest_rel = bundle["latest_release"]
                if latest_rel:
                    repo.latest_release_tag = latest_rel.get("tag_name")
                    repo.latest_release_at = parse_gh_datetime(latest_rel.get("published_at"))
                repo.sync_window_days = settings.sync_window_days
                await session.flush()

                await _update_job(
                    session,
                    job,
                    repository_id=repo.id,
                    stage="Syncing pull requests & reviews",
                    progress_pct=35,
                )
                raw_prs = await gh.fetch_pull_requests(
                    repo.owner, repo.name, since_dt, max_items=settings.max_prs_per_sync
                )

                await _update_job(
                    session,
                    job,
                    stage="Syncing issues & starter quests",
                    progress_pct=65,
                )
                raw_issues = await gh.fetch_issues(
                    repo.owner, repo.name, since_dt, max_items=settings.max_issues_per_sync
                )

                has_graphql_timing = gh.has_graphql_timing
                was_truncated = gh.last_sync_truncated

            await _update_job(
                session,
                job,
                stage="Computing health score & collaboration graph",
                progress_pct=82,
            )

            # Clear previous sync snapshot rows for idempotent refresh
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
            contrib_stats: dict[int, dict[str, Any]] = {}

            def ensure_stat(c: Contributor, role: str = "external") -> dict[str, Any]:
                if c.id not in contrib_stats:
                    contrib_stats[c.id] = {
                        "role": role,
                        "commits_count": 0,
                        "prs_opened": 0,
                        "prs_merged": 0,
                        "reviews_given": 0,
                        "last_active_at": None,
                    }
                elif role == "maintainer":
                    contrib_stats[c.id]["role"] = "maintainer"
                return contrib_stats[c.id]

            # Seed REST commit counts and identify core maintainers from top committers
            human_rest_contribs = [
                rc
                for rc in bundle["contributors"]
                if rc.get("login") and not is_bot_login(rc.get("login"))
            ]
            total_rest_commits = sum(int(rc.get("contributions", 0)) for rc in human_rest_contribs) or 1

            for idx, rc in enumerate(bundle["contributors"]):
                login = rc.get("login")
                if not login:
                    continue
                c = await _get_or_create_contributor(
                    session,
                    contrib_cache,
                    login,
                    avatar_url=rc.get("avatar_url"),
                    github_id=rc.get("id"),
                )
                commits_num = int(rc.get("contributions", 0))
                is_likely_maintainer = (
                    not c.is_bot
                    and (
                        login.lower() == repo.owner.lower()
                        or (idx < 3 and commits_num / total_rest_commits >= 0.12)
                    )
                )
                st = ensure_stat(c, role="maintainer" if is_likely_maintainer else "external")
                st["commits_count"] = commits_num

            pr_records: list[PRRecord] = []
            recent_merged_titles: list[str] = []
            evidence_links: list[dict[str, Any]] = []

            for raw_pr in raw_prs:
                author_data = raw_pr.get("author") or {}
                author_login = author_data.get("login")
                author_obj: Contributor | None = None
                if author_login:
                    author_obj = await _get_or_create_contributor(
                        session,
                        contrib_cache,
                        author_login,
                        avatar_url=author_data.get("avatarUrl"),
                    )

                assoc = raw_pr.get("authorAssociation", "NONE")
                is_ext = is_external_association(assoc)
                created_at = parse_gh_datetime(raw_pr.get("createdAt")) or datetime.now(timezone.utc)
                merged_at = parse_gh_datetime(raw_pr.get("mergedAt"))
                closed_at = parse_gh_datetime(raw_pr.get("closedAt"))

                review_nodes = (raw_pr.get("reviews") or {}).get("nodes") or []
                comment_nodes = (raw_pr.get("comments") or {}).get("nodes") or []

                first_rev = _first_non_author_timestamp(review_nodes, author_login, "submittedAt")
                first_cmt = _first_non_author_timestamp(comment_nodes, author_login, "createdAt")
                candidates = [t for t in (first_rev, first_cmt) if t is not None]
                first_resp = min(candidates) if candidates else None

                pr_model = PullRequest(
                    repository_id=repo.id,
                    github_number=int(raw_pr["number"]),
                    author_id=author_obj.id if author_obj else None,
                    author_association=assoc,
                    is_external=is_ext,
                    state=str(raw_pr.get("state", "OPEN")).lower(),
                    title=str(raw_pr.get("title", ""))[:500],
                    html_url=str(raw_pr.get("url", "")),
                    additions=int(raw_pr.get("additions", 0) or 0),
                    deletions=int(raw_pr.get("deletions", 0) or 0),
                    changed_files=int(raw_pr.get("changedFiles", 0) or 0),
                    created_at=created_at,
                    first_response_at=first_resp,
                    merged_at=merged_at,
                    closed_at=closed_at,
                )
                session.add(pr_model)
                await session.flush()

                if merged_at and len(recent_merged_titles) < 6:
                    recent_merged_titles.append(pr_model.title)
                    if len(evidence_links) < 2:
                        evidence_links.append(
                            {
                                "kind": "pr",
                                "number": pr_model.github_number,
                                "title": pr_model.title,
                                "url": pr_model.html_url,
                            }
                        )

                if author_obj:
                    st = ensure_stat(author_obj, role="external" if is_ext else "maintainer")
                    st["prs_opened"] += 1
                    if merged_at:
                        st["prs_merged"] += 1
                    if not st["last_active_at"] or created_at > st["last_active_at"]:
                        st["last_active_at"] = created_at

                for rev in review_nodes:
                    rev_author = rev.get("author") or {}
                    rev_login = rev_author.get("login")
                    if not rev_login:
                        continue
                    rev_contrib = await _get_or_create_contributor(
                        session,
                        contrib_cache,
                        rev_login,
                        avatar_url=rev_author.get("avatarUrl"),
                    )
                    sub_at = parse_gh_datetime(rev.get("submittedAt")) or created_at
                    session.add(
                        PRReview(
                            pull_request_id=pr_model.id,
                            reviewer_id=rev_contrib.id,
                            state=str(rev.get("state", "COMMENTED")),
                            submitted_at=sub_at,
                        )
                    )
                    if not rev_contrib.is_bot and (not author_obj or rev_contrib.id != author_obj.id):
                        rst = ensure_stat(rev_contrib, role="maintainer")
                        rst["reviews_given"] += 1
                        if not rst["last_active_at"] or sub_at > rst["last_active_at"]:
                            rst["last_active_at"] = sub_at

                pr_records.append(
                    PRRecord(
                        created_at=created_at,
                        first_response_at=first_resp,
                        merged_at=merged_at,
                        closed_at=closed_at,
                        state=pr_model.state,
                        is_external=is_ext,
                        is_bot=author_obj.is_bot if author_obj else False,
                        author_login=author_login,
                        author_association=assoc,
                    )
                )

            issue_records: list[IssueRecord] = []
            starter_issue_titles: list[str] = []

            for raw_issue in raw_issues:
                author_data = raw_issue.get("author") or {}
                author_login = author_data.get("login")
                author_obj = None
                if author_login:
                    author_obj = await _get_or_create_contributor(
                        session,
                        contrib_cache,
                        author_login,
                        avatar_url=author_data.get("avatarUrl"),
                    )
                labels = [
                    lbl["name"]
                    for lbl in ((raw_issue.get("labels") or {}).get("nodes") or [])
                    if lbl.get("name")
                ]
                starter = is_starter_friendly_labels(labels)
                created_at = parse_gh_datetime(raw_issue.get("createdAt")) or datetime.now(timezone.utc)
                closed_at = parse_gh_datetime(raw_issue.get("closedAt"))
                cmt_conn = raw_issue.get("comments") or {}
                cmt_nodes = cmt_conn.get("nodes") or []
                first_resp = _first_non_author_timestamp(cmt_nodes, author_login, "createdAt")
                state_str = str(raw_issue.get("state", "OPEN")).lower()

                issue_model = Issue(
                    repository_id=repo.id,
                    github_number=int(raw_issue["number"]),
                    author_id=author_obj.id if author_obj else None,
                    state=state_str,
                    title=str(raw_issue.get("title", ""))[:500],
                    html_url=str(raw_issue.get("url", "")),
                    labels_json=labels,
                    comments_count=int(cmt_conn.get("totalCount", 0) or 0),
                    is_starter_friendly=starter,
                    created_at=created_at,
                    first_response_at=first_resp,
                    closed_at=closed_at,
                )
                session.add(issue_model)

                if state_str == "open" and starter and len(starter_issue_titles) < 5:
                    starter_issue_titles.append(issue_model.title)
                    if len(evidence_links) < 4:
                        evidence_links.append(
                            {
                                "kind": "issue",
                                "number": issue_model.github_number,
                                "title": issue_model.title,
                                "url": issue_model.html_url,
                            }
                        )

                issue_records.append(
                    IssueRecord(
                        created_at=created_at,
                        first_response_at=first_resp,
                        closed_at=closed_at,
                        state=state_str,
                        is_starter_friendly=starter,
                        is_bot=author_obj.is_bot if author_obj else False,
                    )
                )

            # Fallback evidence from recent PRs/issues if none were merged/starter-labeled
            if len(evidence_links) < 2 and raw_prs:
                for raw_pr in raw_prs[:2]:
                    evidence_links.append(
                        {
                            "kind": "pr",
                            "number": int(raw_pr["number"]),
                            "title": str(raw_pr.get("title", ""))[:120],
                            "url": str(raw_pr.get("url", "")),
                        }
                    )

            human_weights: list[int] = []
            maintainer_weights: list[int] = []
            review_counts: list[int] = []

            for contrib_id, st in contrib_stats.items():
                session.add(
                    RepoContributor(
                        repository_id=repo.id,
                        contributor_id=contrib_id,
                        role=st["role"],
                        commits_count=st["commits_count"],
                        prs_opened=st["prs_opened"],
                        prs_merged=st["prs_merged"],
                        reviews_given=st["reviews_given"],
                        last_active_at=st["last_active_at"],
                    )
                )
                c_obj = await session.get(Contributor, contrib_id)
                if c_obj and not c_obj.is_bot:
                    weight = st["prs_merged"] * 3 + st["reviews_given"] * 2 + min(st["commits_count"], 50)
                    if weight > 0:
                        human_weights.append(weight)
                        if st["role"] == "maintainer":
                            maintainer_weights.append(weight)
                    if st["reviews_given"] > 0:
                        review_counts.append(st["reviews_given"])

            rollups = build_weekly_rollups(
                prs=pr_records,
                issues=issue_records,
                commit_weeks=bundle["commit_activity"],
            )
            for row in rollups:
                session.add(WeeklyActivityRollup(repository_id=repo.id, **row))

            assessment = compute_health_assessment(
                prs=pr_records,
                issues=issue_records,
                rollups=rollups,
                contributor_weights=human_weights,
                latest_release_at=repo.latest_release_at,
                maintainer_weights=maintainer_weights,
                review_counts=review_counts,
                open_issues_count=repo.open_issues_count,
                has_graphql_timing=has_graphql_timing,
                was_truncated=was_truncated,
            )
            assessment["oss_metrics"]["evidence_links"] = evidence_links[:4]

            repo.health_score = assessment["health_score"]
            repo.health_breakdown_json = assessment["health_breakdown"]
            repo.oss_metrics_json = assessment["oss_metrics"]
            repo.activity_status = assessment["activity_status"]
            repo.bus_factor = assessment["bus_factor"]
            repo.ai_summary = await generate_repo_brief(
                full_name=repo.full_name,
                primary_language=repo.primary_language,
                assessment=assessment,
                recent_pr_titles=recent_merged_titles,
                starter_issue_titles=starter_issue_titles,
                evidence_links=evidence_links[:4],
            )
            repo.last_synced_at = datetime.now(timezone.utc)

            await _update_job(
                session,
                job,
                repository_id=repo.id,
                status="completed",
                stage="Analysis complete",
                progress_pct=100,
                finished=True,
            )

        except GitHubAPIError as exc:
            await _update_job(
                session,
                job,
                status="failed",
                stage="GitHub API error",
                error_message=str(exc),
                finished=True,
            )
        except Exception:
            logger.exception("Unexpected sync error for job_id=%s repo=%s", job_id, job.repo_full_name)
            await _update_job(
                session,
                job,
                status="failed",
                stage="Unexpected sync error",
                error_message="An internal sync error occurred. Check server logs for details.",
                finished=True,
            )
