"""Transparent repository health scoring, OSS readiness, and anomaly detection."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from statistics import mean, median, pstdev
from typing import Any

BOT_LOGINS = {
    "dependabot",
    "dependabot[bot]",
    "renovate",
    "renovate[bot]",
    "github-actions",
    "github-actions[bot]",
    "codecov",
    "codecov[bot]",
    "stale[bot]",
    "allcontributors[bot]",
    "pre-commit-ci[bot]",
    "mergify[bot]",
}

EXTERNAL_ASSOCIATIONS = {"NONE", "FIRST_TIME_CONTRIBUTOR", "FIRST_TIMER", "CONTRIBUTOR"}
MAINTAINER_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}
STARTER_LABELS = {
    "good first issue",
    "good-first-issue",
    "help wanted",
    "help-wanted",
    "first-timers-only",
    "beginner",
    "starter",
    "easy",
}


def is_bot_login(login: str | None) -> bool:
    """Return True if a GitHub login belongs to a known automation/bot account."""
    if not login:
        return False
    lower = login.lower()
    return lower in BOT_LOGINS or lower.endswith("[bot]")


def is_external_association(author_association: str | None) -> bool:
    """Determine if a PR author is an external/community contributor."""
    if not author_association:
        return True
    upper = author_association.upper()
    if upper in MAINTAINER_ASSOCIATIONS:
        return False
    return upper in EXTERNAL_ASSOCIATIONS or upper not in MAINTAINER_ASSOCIATIONS


def is_starter_friendly_labels(labels: list[str]) -> bool:
    """Return True if any issue label signals a beginner/OSS-friendly task."""
    normalized = {lbl.strip().lower() for lbl in labels}
    if normalized & STARTER_LABELS:
        return True
    return any("good first" in lbl or "help wanted" in lbl for lbl in normalized)


def compute_bus_factor(contribution_counts: list[int], threshold: float = 0.8) -> int:
    """Compute minimum number of contributors responsible for >= 80% of activity."""
    positive = sorted((c for c in contribution_counts if c > 0), reverse=True)
    if not positive:
        return 0
    total = sum(positive)
    running = 0
    count = 0
    for val in positive:
        running += val
        count += 1
        if running / total >= threshold:
            return count
    return count


@dataclass
class PRRecord:
    """Normalized PR input for scoring and rollups."""

    created_at: datetime
    first_response_at: datetime | None
    merged_at: datetime | None
    closed_at: datetime | None
    state: str
    is_external: bool
    is_bot: bool
    author_login: str | None


@dataclass
class IssueRecord:
    """Normalized Issue input for scoring and rollups."""

    created_at: datetime
    first_response_at: datetime | None
    closed_at: datetime | None
    state: str
    is_starter_friendly: bool
    is_bot: bool


def _week_start(dt: datetime) -> date:
    d = dt.astimezone(timezone.utc).date()
    return d - timedelta(days=d.weekday())


def build_weekly_rollups(
    prs: list[PRRecord],
    issues: list[IssueRecord],
    commit_weeks: list[dict[str, Any]],
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Aggregate weekly commit, PR, and issue metrics and flag z-score activity spikes."""
    ref_now = now or datetime.now(timezone.utc)
    start_week = _week_start(ref_now - timedelta(days=364))

    buckets: dict[date, dict[str, Any]] = {}
    cursor = start_week
    end_week = _week_start(ref_now)
    while cursor <= end_week:
        buckets[cursor] = {
            "week_start": cursor,
            "commits_count": 0,
            "prs_opened": 0,
            "prs_merged": 0,
            "external_prs_opened": 0,
            "external_prs_merged": 0,
            "issues_opened": 0,
            "issues_closed": 0,
            "_authors": set(),
            "is_anomaly": False,
            "anomaly_reason": None,
        }
        cursor += timedelta(days=7)

    for cw in commit_weeks:
        ts = cw.get("week")
        if ts is None:
            continue
        wk = _week_start(datetime.fromtimestamp(int(ts), tz=timezone.utc))
        if wk in buckets:
            buckets[wk]["commits_count"] = int(cw.get("total", 0))

    for pr in prs:
        if pr.is_bot:
            continue
        wk_open = _week_start(pr.created_at)
        if wk_open in buckets:
            buckets[wk_open]["prs_opened"] += 1
            if pr.is_external:
                buckets[wk_open]["external_prs_opened"] += 1
            if pr.author_login:
                buckets[wk_open]["_authors"].add(pr.author_login)
        if pr.merged_at:
            wk_merge = _week_start(pr.merged_at)
            if wk_merge in buckets:
                buckets[wk_merge]["prs_merged"] += 1
                if pr.is_external:
                    buckets[wk_merge]["external_prs_merged"] += 1

    for issue in issues:
        if issue.is_bot:
            continue
        wk_open = _week_start(issue.created_at)
        if wk_open in buckets:
            buckets[wk_open]["issues_opened"] += 1
        if issue.closed_at:
            wk_close = _week_start(issue.closed_at)
            if wk_close in buckets:
                buckets[wk_close]["issues_closed"] += 1

    ordered = [buckets[k] for k in sorted(buckets.keys())]
    activity_series = [
        row["commits_count"] + (row["prs_merged"] * 2) for row in ordered
    ]

    # Rolling 12-week z-score anomaly detection for unusual activity spikes.
    for idx, row in enumerate(ordered):
        row["active_contributors"] = len(row.pop("_authors"))
        if idx < 8:
            continue
        window = activity_series[max(0, idx - 12) : idx]
        avg = mean(window)
        std = pstdev(window) if len(window) > 1 else 0.0
        current = activity_series[idx]
        if current >= 10 and ((std > 0 and (current - avg) / std >= 2.2) or (avg > 0 and current >= avg * 2.8)):
            ratio = round(current / max(avg, 1.0), 1)
            row["is_anomaly"] = True
            row["anomaly_reason"] = (
                f"{ratio}x above 12-week baseline ({row['commits_count']} commits, {row['prs_merged']} PRs merged)"
            )

    return ordered


def compute_health_assessment(
    prs: list[PRRecord],
    issues: list[IssueRecord],
    rollups: list[dict[str, Any]],
    contributor_weights: list[int],
    latest_release_at: datetime | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Calculate transparent 0-100 Health Score, OSS readiness metrics, and status."""
    ref_now = now or datetime.now(timezone.utc)
    cutoff_90d = ref_now - timedelta(days=90)
    cutoff_180d = ref_now - timedelta(days=180)

    human_prs = [p for p in prs if not p.is_bot]
    human_issues = [i for i in issues if not i.is_bot]

    # 1. Maintenance Cadence (20 pts)
    recent_rollups_90d = rollups[-12:] if len(rollups) >= 12 else rollups
    active_weeks_90d = sum(
        1 for r in recent_rollups_90d if (r["commits_count"] + r["prs_merged"]) > 0
    )
    total_weeks_90d = max(len(recent_rollups_90d), 1)
    week_ratio = min(active_weeks_90d / total_weeks_90d, 1.0)
    release_bonus = 4.0 if (latest_release_at and latest_release_at >= cutoff_180d) else 1.0
    cadence_score = round(min(20.0, week_ratio * 16.0 + release_bonus), 1)

    # 2. External PR Responsiveness (20 pts)
    ext_prs = [p for p in human_prs if p.is_external]
    core_prs = [p for p in human_prs if not p.is_external]

    ext_closed_or_merged = [p for p in ext_prs if p.merged_at or p.closed_at]
    ext_merged = [p for p in ext_prs if p.merged_at]
    ext_merge_rate = (
        len(ext_merged) / len(ext_closed_or_merged) if ext_closed_or_merged else (0.5 if ext_prs else 0.0)
    )

    ext_response_hours = [
        max((p.first_response_at - p.created_at).total_seconds() / 3600.0, 0.1)
        for p in ext_prs
        if p.first_response_at
    ]
    median_ext_response_h = round(median(ext_response_hours), 1) if ext_response_hours else None

    if not ext_prs:
        ext_resp_score = 10.0  # Neutral baseline if no external PRs in window
        ext_note = "No external PRs observed in the last 12 months."
    else:
        if median_ext_response_h is None:
            speed_pts = 5.0
        elif median_ext_response_h <= 24:
            speed_pts = 12.0
        elif median_ext_response_h <= 72:
            speed_pts = 9.0
        elif median_ext_response_h <= 168:
            speed_pts = 6.0
        else:
            speed_pts = 2.0
        merge_pts = min(8.0, ext_merge_rate * 10.0)
        ext_resp_score = round(min(20.0, speed_pts + merge_pts), 1)
        ext_note = (
            f"{round(ext_merge_rate * 100)}% external merge rate"
            + (f", {median_ext_response_h}h median first response" if median_ext_response_h is not None else "")
        )

    # 3. Bus Factor & Diversity (20 pts)
    bus_factor = compute_bus_factor(contributor_weights, threshold=0.8)
    if bus_factor >= 5:
        bus_score = 20.0
    elif bus_factor == 4:
        bus_score = 17.0
    elif bus_factor == 3:
        bus_score = 14.0
    elif bus_factor == 2:
        bus_score = 10.0
    elif bus_factor == 1:
        bus_score = 5.0
    else:
        bus_score = 2.0

    # 4. Issue Triage Velocity (20 pts)
    recent_issues_90d = [i for i in human_issues if i.created_at >= cutoff_90d]
    closed_issues_90d = [i for i in recent_issues_90d if i.closed_at is not None]
    issue_close_ratio = (
        len(closed_issues_90d) / len(recent_issues_90d) if recent_issues_90d else 0.65
    )
    issue_resp_hours = [
        max((i.first_response_at - i.created_at).total_seconds() / 3600.0, 0.1)
        for i in human_issues
        if i.first_response_at
    ]
    median_issue_response_h = round(median(issue_resp_hours), 1) if issue_resp_hours else None
    if median_issue_response_h is None:
        issue_speed_pts = 7.0
    elif median_issue_response_h <= 24:
        issue_speed_pts = 11.0
    elif median_issue_response_h <= 72:
        issue_speed_pts = 8.5
    elif median_issue_response_h <= 168:
        issue_speed_pts = 5.5
    else:
        issue_speed_pts = 2.5
    triage_score = round(min(20.0, issue_speed_pts + min(9.0, issue_close_ratio * 10.0)), 1)

    # 5. Activity Stability (20 pts)
    recent_26w = rollups[-26:] if len(rollups) >= 26 else rollups
    non_zero_26w = sum(1 for r in recent_26w if (r["commits_count"] + r["prs_merged"]) > 0)
    consistency_ratio = non_zero_26w / max(len(recent_26w), 1)
    stability_score = round(min(20.0, consistency_ratio * 20.0), 1)

    total_score = round(
        cadence_score + ext_resp_score + bus_score + triage_score + stability_score, 1
    )

    # Status classification: Active vs Stable vs Abandoned
    commits_90d = sum(r["commits_count"] for r in recent_rollups_90d)
    merges_90d = sum(r["prs_merged"] for r in recent_rollups_90d)
    commits_180d = sum(
        r["commits_count"] + r["prs_merged"]
        for r in rollups
        if r["week_start"] >= cutoff_180d.date()
    )
    if commits_180d == 0 and (latest_release_at is None or latest_release_at < cutoff_180d):
        activity_status = "abandoned"
    elif (commits_90d + merges_90d) >= 8 or active_weeks_90d >= 4:
        activity_status = "active"
    elif issue_close_ratio >= 0.5 or (median_issue_response_h is not None and median_issue_response_h <= 96):
        activity_status = "stable"
    else:
        activity_status = "abandoned" if total_score < 35 else "stable"

    core_merged = [p for p in core_prs if p.merged_at]
    core_closed_or_merged = [p for p in core_prs if p.merged_at or p.closed_at]
    core_merge_rate = (
        len(core_merged) / len(core_closed_or_merged) if core_closed_or_merged else 0.0
    )

    starter_open_count = sum(
        1 for i in human_issues if i.state.lower() == "open" and i.is_starter_friendly
    )

    breakdown = {
        "maintenance_cadence": {
            "score": cadence_score,
            "max": 20,
            "detail": f"Active in {active_weeks_90d}/{min(total_weeks_90d, 12)} recent weeks",
        },
        "external_pr_responsiveness": {
            "score": ext_resp_score,
            "max": 20,
            "detail": ext_note,
        },
        "bus_factor_diversity": {
            "score": bus_score,
            "max": 20,
            "detail": f"Bus factor of {bus_factor} (contributors covering 80% of activity)",
        },
        "issue_triage_velocity": {
            "score": triage_score,
            "max": 20,
            "detail": f"{round(issue_close_ratio * 100)}% of 90-day issues resolved",
        },
        "activity_stability": {
            "score": stability_score,
            "max": 20,
            "detail": f"Consistent activity across {non_zero_26w}/{max(len(recent_26w), 1)} weeks",
        },
    }

    oss_metrics = {
        "external_prs_total": len(ext_prs),
        "external_prs_merged": len(ext_merged),
        "external_merge_rate_pct": round(ext_merge_rate * 100, 1),
        "core_prs_total": len(core_prs),
        "core_merge_rate_pct": round(core_merge_rate * 100, 1),
        "median_external_response_hours": median_ext_response_h,
        "median_issue_response_hours": median_issue_response_h,
        "starter_issues_open": starter_open_count,
        "commits_90d": commits_90d,
        "prs_merged_90d": merges_90d,
    }

    return {
        "health_score": total_score,
        "health_breakdown": breakdown,
        "oss_metrics": oss_metrics,
        "activity_status": activity_status,
        "bus_factor": bus_factor,
    }


def build_grounded_brief(
    full_name: str,
    primary_language: str | None,
    assessment: dict[str, Any],
    recent_pr_titles: list[str],
    starter_issue_titles: list[str],
) -> str:
    """Create a concise, grounded repository & OSS onboarding brief from computed metrics."""
    status = assessment["activity_status"].upper()
    score = assessment["health_score"]
    bus = assessment["bus_factor"]
    oss = assessment["oss_metrics"]

    resp_str = (
        f"{oss['median_external_response_hours']}h median first review"
        if oss["median_external_response_hours"] is not None
        else "limited recent review timing data"
    )

    lines = [
        f"{full_name} ({primary_language or 'Multi-language'}) scores {score}/100 ({status}) with a bus factor of {bus}.",
        f"Community PRs see a {oss['external_merge_rate_pct']}% merge rate with {resp_str}, and {oss['starter_issues_open']} starter-friendly issues are currently open.",
    ]
    if recent_pr_titles:
        sample = "; ".join(recent_pr_titles[:3])
        lines.append(f"Recent development focus: {sample}.")
    if starter_issue_titles:
        lines.append(f"Suggested entry point: \"{starter_issue_titles[0]}\".")
    elif bus <= 2:
        lines.append("Contributor opportunity: Maintainer bandwidth is concentrated—reviewing docs, tests, or triaging open issues has high impact.")
    return " ".join(lines)
