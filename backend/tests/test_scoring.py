"""Unit tests for repository health scoring, 4-state classification, confidence, and anomalies."""

from datetime import UTC, datetime, timedelta

from app.analytics.scoring import (
    IssueRecord,
    PRRecord,
    build_weekly_rollups,
    classify_issue_difficulty,
    compute_bus_factor,
    compute_health_assessment,
    is_bot_login,
    is_external_association,
    is_first_time_association,
    is_starter_friendly_labels,
    score_issue_opportunity,
)


def test_bot_external_and_difficulty_classification() -> None:
    assert is_bot_login("dependabot[bot]") is True
    assert is_bot_login("renovate") is True
    assert is_bot_login("alice-dev") is False

    assert is_external_association("FIRST_TIME_CONTRIBUTOR") is True
    assert is_first_time_association("FIRST_TIME_CONTRIBUTOR") is True
    assert is_first_time_association("CONTRIBUTOR") is False
    assert is_external_association("NONE") is True
    assert is_external_association("MEMBER") is False
    assert is_external_association("OWNER") is False

    assert is_starter_friendly_labels(["bug", "Good First Issue"]) is True
    assert is_starter_friendly_labels(["help wanted"]) is True
    assert is_starter_friendly_labels(["wontfix"]) is False

    assert classify_issue_difficulty(["good first issue"], 1) == "starter"
    assert classify_issue_difficulty(["bug"], 2) == "intermediate"
    assert classify_issue_difficulty(["architecture", "rfc"], 12) == "advanced"

    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    opp_best, reason_best = score_issue_opportunity(
        ["good first issue"],
        0,
        now - timedelta(days=3),
        True,
        assignees_count=0,
        has_linked_pr=False,
        maintainer_responded=True,
        now=now,
    )
    opp_assigned, reason_assigned = score_issue_opportunity(
        ["good first issue"],
        0,
        now - timedelta(days=3),
        True,
        assignees_count=1,
        has_linked_pr=False,
        maintainer_responded=True,
        now=now,
    )
    opp_pr_open, reason_pr = score_issue_opportunity(
        ["good first issue"],
        1,
        now - timedelta(days=3),
        True,
        assignees_count=0,
        has_linked_pr=True,
        maintainer_responded=True,
        now=now,
    )
    opp_stale, _ = score_issue_opportunity(
        ["bug"],
        14,
        now - timedelta(days=300),
        False,
        maintainer_responded=False,
        now=now,
    )
    assert opp_best > opp_assigned
    assert opp_best > opp_pr_open
    assert opp_best > opp_stale
    assert "already assigned" in reason_assigned.lower()
    assert "pr already exists" in reason_pr.lower()
    assert "maintainer replied" in reason_best.lower()


def test_bus_factor_computation() -> None:
    assert compute_bus_factor([90, 5, 5]) == 1
    assert compute_bus_factor([20, 20, 20, 20, 20]) == 4
    assert compute_bus_factor([]) == 0


def test_four_state_health_classification() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)

    # 1. Active repo
    active_prs = [
        PRRecord(
            created_at=now - timedelta(days=i * 5 + 2),
            first_response_at=now - timedelta(days=i * 5 + 1, hours=12),
            merged_at=now - timedelta(days=i * 5 + 1),
            closed_at=now - timedelta(days=i * 5 + 1),
            state="merged",
            is_external=(i % 2 == 0),
            is_bot=False,
            author_login=f"dev{i % 6}",
            author_association="FIRST_TIME_CONTRIBUTOR" if i % 4 == 0 else "CONTRIBUTOR",
        )
        for i in range(20)
    ]
    active_issues = [
        IssueRecord(
            created_at=now - timedelta(days=i * 6 + 3),
            first_response_at=now - timedelta(days=i * 6 + 2),
            closed_at=None if i == 0 else now - timedelta(days=i * 6 + 1),
            state="open" if i == 0 else "closed",
            is_starter_friendly=(i == 0),
            is_bot=False,
        )
        for i in range(12)
    ]
    commit_weeks = [
        {"week": int((now - timedelta(days=(51 - w) * 7)).timestamp()), "total": 15}
        for w in range(52)
    ]
    rollups = build_weekly_rollups(active_prs, active_issues, commit_weeks, now=now)
    healthy = compute_health_assessment(
        prs=active_prs,
        issues=active_issues,
        rollups=rollups,
        contributor_weights=[30, 28, 25, 22, 18, 15],
        latest_release_at=now - timedelta(days=14),
        maintainer_weights=[30, 28, 25, 22],
        review_counts=[8, 7, 6, 5],
        open_issues_count=12,
        has_graphql_timing=True,
        now=now,
    )
    assert healthy["activity_status"] == "active"
    assert healthy["health_score"] >= 80
    assert healthy["oss_metrics"]["health_confidence"]["level"] == "high"
    assert healthy["oss_metrics"]["first_time_prs_total"] > 0
    assert healthy["oss_metrics"]["returning_external_prs_total"] > 0

    # 2. Stable mature repo: low commit activity MUST NOT be marked abandoned when backlog is clean
    stable_rollups = build_weekly_rollups([], [], [], now=now)
    stable = compute_health_assessment(
        prs=[],
        issues=[
            IssueRecord(
                created_at=now - timedelta(days=20),
                first_response_at=now - timedelta(days=19),
                closed_at=now - timedelta(days=18),
                state="closed",
                is_starter_friendly=False,
                is_bot=False,
            )
        ],
        rollups=stable_rollups,
        contributor_weights=[300, 90, 20],
        latest_release_at=now - timedelta(days=200),
        open_issues_count=4,
        has_graphql_timing=False,
        now=now,
    )
    assert stable["activity_status"] == "stable"

    # 3. At Risk repo: low activity + unreviewed external PRs + single-maintainer slow responses
    at_risk_prs = [
        PRRecord(
            created_at=now - timedelta(days=40 + i * 10),
            first_response_at=None,
            merged_at=None,
            closed_at=None,
            state="open",
            is_external=True,
            is_bot=False,
            author_login=f"ext{i}",
            author_association="FIRST_TIME_CONTRIBUTOR",
        )
        for i in range(4)
    ]
    at_risk = compute_health_assessment(
        prs=at_risk_prs,
        issues=[],
        rollups=stable_rollups,
        contributor_weights=[50],
        latest_release_at=now - timedelta(days=240),
        maintainer_weights=[50],
        open_issues_count=40,
        has_graphql_timing=True,
        now=now,
    )
    assert at_risk["activity_status"] == "at_risk"

    # 4. Abandoned repo: zero commits/releases + stale backlog & unanswered PRs
    stale_prs = [
        PRRecord(
            created_at=now - timedelta(days=250),
            first_response_at=None,
            merged_at=None,
            closed_at=None,
            state="open",
            is_external=True,
            is_bot=False,
            author_login=f"stranger{i}",
        )
        for i in range(3)
    ]
    stale_rollups = build_weekly_rollups(stale_prs, [], [], now=now)
    abandoned = compute_health_assessment(
        prs=stale_prs,
        issues=[],
        rollups=stale_rollups,
        contributor_weights=[10],
        latest_release_at=now - timedelta(days=420),
        open_issues_count=120,
        now=now,
    )
    assert abandoned["activity_status"] == "abandoned"

    # 5. Archived repository is always classified abandoned regardless of open issue count
    archived = compute_health_assessment(
        prs=[],
        issues=[],
        rollups=stable_rollups,
        contributor_weights=[10],
        latest_release_at=now - timedelta(days=200),
        open_issues_count=2,
        is_archived=True,
        now=now,
    )
    assert archived["activity_status"] == "abandoned"


def test_weekly_rollup_spike_detection() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    commit_weeks = []
    for w in range(52):
        wk_dt = now - timedelta(days=(51 - w) * 7)
        total = 55 if w == 48 else 6
        commit_weeks.append({"week": int(wk_dt.timestamp()), "total": total})

    rollups = build_weekly_rollups([], [], commit_weeks, now=now)
    anomalies = [r for r in rollups if r["is_anomaly"]]
    assert len(anomalies) == 1
    assert "above 12-week baseline" in anomalies[0]["anomaly_reason"]


def test_small_sample_empty_and_slow_review_calibration() -> None:
    now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    rollups = build_weekly_rollups([], [], [], now=now)

    # 1. Empty repository (0 PRs, 0 issues) -> no crashes, low confidence
    empty = compute_health_assessment(
        prs=[],
        issues=[],
        rollups=rollups,
        contributor_weights=[],
        latest_release_at=None,
        open_issues_count=0,
        has_graphql_timing=True,
        now=now,
    )
    assert empty["oss_metrics"]["health_confidence"]["level"] == "low"
    assert empty["health_breakdown"]["external_pr_responsiveness"]["score"] == 10.0
    assert (
        empty["health_breakdown"]["external_pr_responsiveness"]["data_availability"]
        == "insufficient_sample"
    )

    # 2. Tiny sample (2/2 external PRs merged) -> smoothed and capped <= 14.0, low confidence
    tiny_prs = [
        PRRecord(
            created_at=now - timedelta(days=10 + i),
            first_response_at=now - timedelta(days=10 + i) + timedelta(hours=4),
            merged_at=now - timedelta(days=9 + i),
            closed_at=now - timedelta(days=9 + i),
            state="merged",
            is_external=True,
            is_bot=False,
            author_login=f"newcomer{i}",
        )
        for i in range(2)
    ]
    tiny = compute_health_assessment(
        prs=tiny_prs,
        issues=[],
        rollups=rollups,
        contributor_weights=[10, 10],
        latest_release_at=now - timedelta(days=5),
        now=now,
    )
    ext_pillar = tiny["health_breakdown"]["external_pr_responsiveness"]
    assert ext_pillar["confidence"] == "low"
    assert ext_pillar["score"] <= 14.0
    assert "(2/2 closed/merged)" in ext_pillar["detail"]

    # 3. High merge rate (8/8 = 100%) but extremely slow reviews (20 days = 480h) -> capped <= 10.0
    slow_prs = [
        PRRecord(
            created_at=now - timedelta(days=40 + i * 5),
            first_response_at=now - timedelta(days=40 + i * 5) + timedelta(days=20),
            merged_at=now - timedelta(days=19 + i * 5),
            closed_at=now - timedelta(days=19 + i * 5),
            state="merged",
            is_external=True,
            is_bot=False,
            author_login=f"patient{i}",
        )
        for i in range(8)
    ]
    slow = compute_health_assessment(
        prs=slow_prs,
        issues=[],
        rollups=rollups,
        contributor_weights=[30, 20],
        latest_release_at=now - timedelta(days=10),
        now=now,
    )
    slow_pillar = slow["health_breakdown"]["external_pr_responsiveness"]
    assert slow_pillar["score"] <= 10.0
    assert "slow" in slow_pillar["explanation"].lower()

    # 4. Public REST mode unavailable timing vs measured poor timing
    unavail = compute_health_assessment(
        prs=[
            PRRecord(
                created_at=now - timedelta(days=5),
                first_response_at=None,
                merged_at=now - timedelta(days=3),
                closed_at=now - timedelta(days=3),
                state="merged",
                is_external=True,
                is_bot=False,
                author_login="ext",
            )
        ],
        issues=[],
        rollups=rollups,
        contributor_weights=[10],
        latest_release_at=now - timedelta(days=5),
        has_graphql_timing=False,
        now=now,
    )
    assert (
        unavail["health_breakdown"]["external_pr_responsiveness"]["data_availability"]
        == "timing_unavailable"
    )
