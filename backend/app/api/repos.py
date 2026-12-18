"""Repository analysis, OSS quest board, collaboration network, and comparison routes."""

import hashlib
import hmac
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import String, cast, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.scoring import classify_issue_difficulty, score_issue_opportunity
from app.api.deps import get_optional_user
from app.core.config import get_settings
from app.core.rate_limit import enforce_analyze_rate_limit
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
from app.db.session import get_db
from app.worker.main import enqueue_sync_job

router = APIRouter(prefix="/api", tags=["repositories"])

REPO_PATTERN = re.compile(
    r"^(?:https?://github\.com/)?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git|/.*)?$"
)


class AnalyzeRepoRequest(BaseModel):
    """Payload requesting analysis of a public GitHub repository."""

    repo: str
    force: bool = False
    github_token: str | None = None


def parse_repo_slug(raw: str) -> str:
    """Normalize a GitHub URL or `owner/repo` string into canonical `owner/name`."""
    cleaned = raw.strip().strip("/")
    match = REPO_PATTERN.match(cleaned)
    if not match:
        raise HTTPException(
            status_code=422,
            detail="Invalid repository format. Use 'owner/repo' or a GitHub repository URL.",
        )
    owner, name = match.group(1), match.group(2)
    return f"{owner}/{name}"


async def _get_repo_or_404(db: AsyncSession, owner: str, name: str) -> Repository:
    res = await db.execute(
        select(Repository).where(Repository.full_name.ilike(f"{owner}/{name}"))
    )
    repo = res.scalar_one_or_none()
    if not repo:
        raise HTTPException(
            status_code=404,
            detail=f"Repository '{owner}/{name}' has not been analyzed yet.",
        )
    return repo


def _serialize_repo_card(repo: Repository) -> dict[str, Any]:
    return {
        "id": repo.id,
        "owner": repo.owner,
        "name": repo.name,
        "full_name": repo.full_name,
        "description": repo.description,
        "html_url": repo.html_url,
        "primary_language": repo.primary_language,
        "stars": repo.stars,
        "forks": repo.forks,
        "open_issues_count": repo.open_issues_count,
        "health_score": repo.health_score,
        "activity_status": repo.activity_status,
        "bus_factor": repo.bus_factor,
        "oss_metrics": repo.oss_metrics_json,
        "is_demo": repo.is_demo,
        "last_synced_at": repo.last_synced_at.isoformat() if repo.last_synced_at else None,
    }


@router.get("/repos")
async def list_repositories(
    q: str | None = Query(default=None),
    status: str | None = Query(default=None),
    language: str | None = Query(default=None),
    min_health: float | None = Query(default=None, ge=0, le=100),
    sort: str = Query(default="health"),
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List analyzed/cached repositories using SQL filtering, sorting, and pagination."""
    conditions = []
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        conditions.append(
            or_(
                Repository.full_name.ilike(pattern),
                func.coalesce(Repository.description, "").ilike(pattern),
                func.coalesce(cast(Repository.topics_json, String), "").ilike(pattern),
            )
        )
    if status and status.strip():
        conditions.append(func.lower(Repository.activity_status) == status.strip().lower())
    if language and language.strip():
        conditions.append(
            func.lower(func.coalesce(Repository.primary_language, "")) == language.strip().lower()
        )
    if min_health is not None:
        conditions.append(Repository.health_score >= min_health)

    if sort == "stars":
        order_clauses: tuple[Any, ...] = (desc(Repository.stars), desc(Repository.health_score))
    elif sort == "response_time":
        response_hours = func.coalesce(
            Repository.oss_metrics_json["median_external_response_hours"].as_float(),
            1e9,
        )
        order_clauses = (response_hours.asc(), desc(Repository.health_score))
    elif sort == "synced":
        order_clauses = (Repository.last_synced_at.desc().nulls_last(), desc(Repository.id))
    else:
        order_clauses = (desc(Repository.health_score), desc(Repository.stars))

    total_stmt = select(func.count(Repository.id)).where(*conditions)
    total = int((await db.execute(total_stmt)).scalar_one() or 0)

    lang_stmt = (
        select(Repository.primary_language)
        .where(Repository.primary_language.is_not(None), Repository.primary_language != "")
        .distinct()
        .order_by(Repository.primary_language)
    )
    available_languages = [row[0] for row in (await db.execute(lang_stmt)).all() if row[0]]

    stmt = (
        select(Repository)
        .where(*conditions)
        .order_by(*order_clauses)
        .limit(limit)
        .offset(offset)
    )
    repos = (await db.execute(stmt)).scalars().all()

    return {
        "repositories": [_serialize_repo_card(r) for r in repos],
        "total": total,
        "limit": limit,
        "offset": offset,
        "available_languages": available_languages,
    }


@router.post("/repos/analyze")
async def analyze_repository(
    payload: AnalyzeRepoRequest,
    request: Request,
    user: User | None = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Trigger async analysis for a repository, or return cached snapshot if fresh."""
    await enforce_analyze_rate_limit(request, force=payload.force)
    full_name = parse_repo_slug(payload.repo)
    settings = get_settings()

    res = await db.execute(select(Repository).where(Repository.full_name.ilike(full_name)))
    existing = res.scalar_one_or_none()

    if existing and existing.last_synced_at and not payload.force:
        synced_at = existing.last_synced_at
        if synced_at.tzinfo is None:
            synced_at = synced_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - synced_at < timedelta(hours=settings.repo_cache_ttl_hours):
            return {
                "cached": True,
                "job_id": None,
                "status": "completed",
                "full_name": existing.full_name,
            }

    active_res = await db.execute(
        select(SyncJob)
        .where(
            SyncJob.repo_full_name.ilike(full_name),
            SyncJob.status.in_(["queued", "running"]),
        )
        .order_by(desc(SyncJob.id))
        .limit(1)
    )
    active_job = active_res.scalar_one_or_none()
    if active_job:
        return {
            "cached": False,
            "job_id": active_job.id,
            "status": active_job.status,
            "full_name": active_job.repo_full_name,
        }

    active_count_res = await db.execute(
        select(func.count(SyncJob.id)).where(SyncJob.status.in_(["queued", "running"]))
    )
    active_count = int(active_count_res.scalar_one() or 0)
    if active_count >= settings.max_concurrent_sync_jobs:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Sync worker queue is at capacity ({settings.max_concurrent_sync_jobs} concurrent jobs). "
                "Please retry shortly."
            ),
            headers={"Retry-After": "30"},
        )

    job = SyncJob(
        repository_id=existing.id if existing else None,
        repo_full_name=full_name,
        requested_by_user_id=user.id if user else None,
        status="queued",
        stage="Queued for analysis",
        progress_pct=5,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)

    await enqueue_sync_job(job.id, override_token=payload.github_token)
    return {
        "cached": False,
        "job_id": job.id,
        "status": job.status,
        "full_name": full_name,
    }


@router.get("/jobs/{job_id}")
async def get_sync_job(job_id: int, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Return current progress and status of an async repository sync job."""
    job = await db.get(SyncJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Sync job not found.")
    repo_full_name = job.repo_full_name
    if job.repository_id:
        repo = await db.get(Repository, job.repository_id)
        if repo:
            repo_full_name = repo.full_name
    return {
        "job_id": job.id,
        "repo_full_name": repo_full_name,
        "status": job.status,
        "stage": job.stage,
        "progress_pct": job.progress_pct,
        "error_message": job.error_message,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


@router.get("/repos/{owner}/{name}/overview")
async def get_repo_overview(
    owner: str,
    name: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return health breakdown, language distribution, weekly rollups, and AI brief."""
    repo = await _get_repo_or_404(db, owner, name)

    rollup_res = await db.execute(
        select(WeeklyActivityRollup)
        .where(WeeklyActivityRollup.repository_id == repo.id)
        .order_by(WeeklyActivityRollup.week_start)
    )
    rollups = rollup_res.scalars().all()

    total_bytes = sum(repo.languages_json.values()) or 1
    languages = [
        {
            "name": lang,
            "bytes": b_count,
            "pct": round((b_count / total_bytes) * 100, 1),
        }
        for lang, b_count in sorted(
            repo.languages_json.items(), key=lambda kv: kv[1], reverse=True
        )[:8]
    ]

    anomalies = [
        {"week_start": r.week_start.isoformat(), "reason": r.anomaly_reason}
        for r in rollups
        if r.is_anomaly and r.anomaly_reason
    ]

    return {
        "repository": {
            **_serialize_repo_card(repo),
            "license_name": repo.license_name,
            "topics": repo.topics_json,
            "default_branch": repo.default_branch,
            "latest_release_tag": repo.latest_release_tag,
            "latest_release_at": (
                repo.latest_release_at.isoformat() if repo.latest_release_at else None
            ),
            "ai_summary": repo.ai_summary,
        },
        "health_breakdown": repo.health_breakdown_json,
        "languages": languages,
        "weekly_rollups": [
            {
                "week_start": r.week_start.isoformat(),
                "commits": r.commits_count,
                "prs_opened": r.prs_opened,
                "prs_merged": r.prs_merged,
                "external_prs_opened": r.external_prs_opened,
                "external_prs_merged": r.external_prs_merged,
                "issues_opened": r.issues_opened,
                "issues_closed": r.issues_closed,
                "active_contributors": r.active_contributors,
                "is_anomaly": r.is_anomaly,
                "anomaly_reason": r.anomaly_reason,
            }
            for r in rollups
        ],
        "anomalies": anomalies,
    }


@router.get("/repos/{owner}/{name}/quests")
async def get_repo_quests(
    owner: str,
    name: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return OSS contributor readiness metrics and ranked starter issues."""
    repo = await _get_repo_or_404(db, owner, name)

    issue_res = await db.execute(
        select(Issue)
        .where(Issue.repository_id == repo.id, Issue.state == "open")
        .order_by(desc(Issue.is_starter_friendly), desc(Issue.created_at))
        .limit(30)
    )
    open_issues = issue_res.scalars().all()

    now = datetime.now(timezone.utc)
    enriched_issues = []
    for iss in open_issues:
        labels = iss.labels_json or []
        difficulty = classify_issue_difficulty(labels, iss.comments_count)
        opp_score, opp_reason = score_issue_opportunity(
            labels=labels,
            comments_count=iss.comments_count,
            created_at=iss.created_at,
            is_starter=iss.is_starter_friendly,
            assignees_count=iss.assignees_count,
            has_linked_pr=iss.has_linked_pr,
            maintainer_responded=iss.maintainer_responded,
            now=now,
        )
        enriched_issues.append(
            {
                "number": iss.github_number,
                "title": iss.title,
                "html_url": iss.html_url,
                "labels": labels,
                "comments_count": iss.comments_count,
                "assignees_count": iss.assignees_count,
                "has_linked_pr": iss.has_linked_pr,
                "maintainer_responded": iss.maintainer_responded,
                "is_starter_friendly": iss.is_starter_friendly,
                "difficulty": difficulty,
                "opportunity_score": opp_score,
                "opportunity_reason": opp_reason,
                "created_at": iss.created_at.isoformat(),
            }
        )

    starter_issues = sorted(
        [i for i in enriched_issues if i["is_starter_friendly"]],
        key=lambda x: x["opportunity_score"],
        reverse=True,
    )
    other_open_issues = sorted(
        [i for i in enriched_issues if not i["is_starter_friendly"]],
        key=lambda x: x["opportunity_score"],
        reverse=True,
    )[:12]

    pr_res = await db.execute(
        select(PullRequest)
        .where(PullRequest.repository_id == repo.id, PullRequest.is_external.is_(True))
        .order_by(desc(PullRequest.created_at))
        .limit(12)
    )
    recent_external_prs = [
        {
            "number": pr.github_number,
            "title": pr.title,
            "html_url": pr.html_url,
            "state": pr.state,
            "created_at": pr.created_at.isoformat(),
            "merged_at": pr.merged_at.isoformat() if pr.merged_at else None,
            "response_hours": (
                round((pr.first_response_at - pr.created_at).total_seconds() / 3600.0, 1)
                if pr.first_response_at
                else None
            ),
            "maintainer_response_hours": (
                round(
                    (pr.first_maintainer_response_at - pr.created_at).total_seconds() / 3600.0,
                    1,
                )
                if pr.first_maintainer_response_at
                else None
            ),
        }
        for pr in pr_res.scalars().all()
    ]

    return {
        "full_name": repo.full_name,
        "activity_status": repo.activity_status,
        "oss_metrics": repo.oss_metrics_json,
        "ai_summary": repo.ai_summary,
        "starter_issues": starter_issues,
        "other_open_issues": other_open_issues,
        "recent_external_prs": recent_external_prs,
    }


@router.get("/repos/{owner}/{name}/network")
async def get_repo_network(
    owner: str,
    name: str,
    include_bots: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return PR author-reviewer collaboration graph, top contributors, and heatmap data."""
    repo = await _get_repo_or_404(db, owner, name)

    rc_res = await db.execute(
        select(RepoContributor, Contributor)
        .join(Contributor, RepoContributor.contributor_id == Contributor.id)
        .where(RepoContributor.repository_id == repo.id)
    )
    rows = rc_res.all()

    contrib_map: dict[int, dict[str, Any]] = {}
    top_contributors: list[dict[str, Any]] = []

    for rc, c in rows:
        if not include_bots and c.is_bot:
            continue
        item = {
            "id": c.login,
            "login": c.login,
            "avatar_url": c.avatar_url,
            "role": rc.role,
            "role_method": rc.role_method,
            "role_confidence": rc.role_confidence,
            "is_bot": c.is_bot,
            "commits_count": rc.commits_count,
            "prs_opened": rc.prs_opened,
            "prs_merged": rc.prs_merged,
            "reviews_given": rc.reviews_given,
            "activity_weight": rc.prs_merged * 3 + rc.reviews_given * 2 + min(rc.commits_count, 50),
        }
        contrib_map[c.id] = item
        top_contributors.append(item)

    top_contributors.sort(key=lambda x: x["activity_weight"], reverse=True)

    # Build author <-> reviewer edges from PRReviews
    rev_res = await db.execute(
        select(PullRequest.author_id, PRReview.reviewer_id)
        .join(PRReview, PRReview.pull_request_id == PullRequest.id)
        .where(PullRequest.repository_id == repo.id)
    )
    edge_counts: dict[tuple[str, str], int] = defaultdict(int)
    for author_id, reviewer_id in rev_res.all():
        if not author_id or not reviewer_id or author_id == reviewer_id:
            continue
        author = contrib_map.get(author_id)
        reviewer = contrib_map.get(reviewer_id)
        if not author or not reviewer:
            continue
        edge_counts[(reviewer["login"], author["login"])] += 1

    connected_logins: set[str] = set()
    links = []
    for (src, tgt), weight in sorted(edge_counts.items(), key=lambda kv: kv[1], reverse=True)[:60]:
        connected_logins.add(src)
        connected_logins.add(tgt)
        links.append({"source": src, "target": tgt, "weight": weight})

    # Include top contributors even if no edges exist yet
    for tc in top_contributors[:18]:
        connected_logins.add(tc["login"])

    nodes = [
        {
            "id": tc["login"],
            "role": tc["role"],
            "avatar_url": tc["avatar_url"],
            "weight": max(tc["activity_weight"], 1),
            "reviews_given": tc["reviews_given"],
            "prs_merged": tc["prs_merged"],
        }
        for tc in top_contributors
        if tc["login"] in connected_logins
    ][:30]

    total_reviews = sum(c["reviews_given"] for c in top_contributors) or 1
    top_reviewer = max(top_contributors, key=lambda x: x["reviews_given"], default=None)
    bottleneck_note = None
    if top_reviewer and top_reviewer["reviews_given"] > 0:
        share = round((top_reviewer["reviews_given"] / total_reviews) * 100, 1)
        if share >= 45:
            bottleneck_note = (
                f"@{top_reviewer['login']} handles {share}% of all PR reviews ({top_reviewer['reviews_given']} reviews)."
            )

    rollup_res = await db.execute(
        select(WeeklyActivityRollup)
        .where(WeeklyActivityRollup.repository_id == repo.id)
        .order_by(WeeklyActivityRollup.week_start)
    )
    heatmap = [
        {
            "week_start": r.week_start.isoformat(),
            "intensity": r.commits_count + r.prs_merged * 2 + r.issues_closed,
            "commits": r.commits_count,
            "prs_merged": r.prs_merged,
        }
        for r in rollup_res.scalars().all()
    ]

    return {
        "full_name": repo.full_name,
        "bus_factor": repo.bus_factor,
        "bottleneck_note": bottleneck_note,
        "nodes": nodes,
        "links": links,
        "top_contributors": top_contributors[:15],
        "heatmap": heatmap,
    }


@router.get("/compare")
async def compare_repositories(
    repos: str = Query(..., description="Comma-separated list of owner/name slugs"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Compare up to 4 analyzed repositories side-by-side."""
    slugs = [parse_repo_slug(item) for item in repos.split(",") if item.strip()]
    if not slugs or len(slugs) > 4:
        raise HTTPException(
            status_code=422, detail="Provide between 1 and 4 comma-separated repositories."
        )

    items: list[dict[str, Any]] = []
    for slug in slugs:
        owner, name = slug.split("/", 1)
        repo = await _get_repo_or_404(db, owner, name)
        items.append(
            {
                **_serialize_repo_card(repo),
                "health_breakdown": repo.health_breakdown_json,
                "latest_release_tag": repo.latest_release_tag,
                "ai_summary": repo.ai_summary,
            }
        )
    return {"repositories": items}


@router.get("/system/capabilities")
async def get_system_capabilities() -> dict[str, Any]:
    """Report active database, queue, auth, webhook, and AI capabilities."""
    settings = get_settings()
    db_backend = "sqlite" if settings.database_url.startswith("sqlite") else "postgresql"
    ai_provider = (
        "gemini"
        if settings.gemini_api_key
        else ("openai" if settings.openai_api_key else "deterministic")
    )
    return {
        "database_backend": db_backend,
        "worker_mode": "arq_redis" if settings.use_arq_worker else "in_process_asyncio",
        "oauth_configured": bool(settings.github_client_id and settings.github_client_secret),
        "fallback_token_configured": bool(settings.github_fallback_token),
        "webhook_configured": bool(settings.github_webhook_secret),
        "ai_provider": ai_provider,
    }


@router.post("/webhooks/github")
async def github_webhook(
    request: Request,
    x_github_event: str = Header(default="ping"),
    x_hub_signature_256: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Verify GitHub webhook signature and queue refresh sync for tracked repositories."""
    settings = get_settings()
    raw_body = await request.body()

    if not settings.github_webhook_secret:
        raise HTTPException(
            status_code=503,
            detail="GitHub webhook secret is not configured.",
        )
    if not x_hub_signature_256 or not x_hub_signature_256.startswith("sha256="):
        raise HTTPException(status_code=401, detail="Missing webhook signature.")
    expected = (
        "sha256="
        + hmac.new(
            settings.github_webhook_secret.encode("utf-8"),
            raw_body,
            hashlib.sha256,
        ).hexdigest()
    )
    if not hmac.compare_digest(expected, x_hub_signature_256):
        raise HTTPException(status_code=401, detail="Invalid webhook signature.")

    if x_github_event == "ping":
        return {"accepted": True, "event": "ping"}

    if x_github_event not in {"push", "pull_request", "pull_request_review", "issues", "release"}:
        return {"accepted": False, "reason": f"Ignored event: {x_github_event}"}

    payload = await request.json()
    full_name = (payload.get("repository") or {}).get("full_name")
    if not full_name:
        raise HTTPException(status_code=422, detail="Missing repository.full_name in payload.")

    res = await db.execute(select(Repository).where(Repository.full_name.ilike(full_name)))
    tracked = res.scalar_one_or_none()
    if not tracked:
        return {"accepted": False, "reason": f"Repository {full_name} is not currently tracked."}

    job = SyncJob(
        repository_id=tracked.id,
        repo_full_name=tracked.full_name,
        status="queued",
        stage=f"Triggered by GitHub {x_github_event} webhook",
        progress_pct=5,
    )
    db.add(job)
    await db.commit()
    await db.refresh(job)
    await enqueue_sync_job(job.id)
    return {"accepted": True, "job_id": job.id, "full_name": tracked.full_name}
