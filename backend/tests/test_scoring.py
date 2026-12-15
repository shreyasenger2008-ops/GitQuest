"""Unit tests for repository health scoring, bot filtering, bus factor, and anomaly detection."""

from datetime import datetime, timedelta, timezone

from app.analytics.scoring import (
    IssueRecord,
    PRRecord,
    build_weekly_rollups,
    compute_bus_factor,
    compute_health_assessment,
    is_bot_login,
    is_external_association,
    is_starter_friendly_labels,
)


def test_bot_and_external_classification() -> None:
    assert is_bot_login("dependabot[bot]") is True
    assert is_bot_login("renovate") is True
    assert is_bot_login("alice-dev") is False

    assert is_external_association("FIRST_TIME_CONTRIBUTOR") is True
    assert is_external_association("NONE") is True
    assert is_external_association("MEMBER") is False
    assert is_external_association("OWNER") is False

    assert is_starter_friendly_labels(["bug", "Good First Issue"]) is True
    assert is_starter_friendly_labels(["help wanted"]) is True
    assert is_starter_friendly_labels(["wontfix"]) is False


def test_bus_factor_computation() -> None:
    # One dominant contributor -> bus factor 1
    assert compute_bus_factor([90, 5, 5]) == 1
    # Even distribution across 5 contributors -> 4 needed to reach 80%
    assert compute_bus_factor([20, 20, 20, 20, 20]) == 4
    assert compute_bus_factor([]) == 0


def test_health_assessment_active_vs_abandoned() -> None:
    now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)

    # Healthy active repo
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
        now=now,
    )
    assert healthy["activity_status"] == "active"
    assert healthy["health_score"] >= 80
    assert healthy["bus_factor"] >= 4
    assert healthy["oss_metrics"]["starter_issues_open"] == 1

    # Abandoned repo (no commits/releases in > 180 days)
    stale_prs = [
        PRRecord(
            created_at=now - timedelta(days=250),
            first_response_at=None,
            merged_at=None,
            closed_at=None,
            state="open",
            is_external=True,
            is_bot=False,
            author_login="stranger",
        )
    ]
    stale_rollups = build_weekly_rollups(stale_prs, [], [], now=now)
    abandoned = compute_health_assessment(
        prs=stale_prs,
        issues=[],
        rollups=stale_rollups,
        contributor_weights=[10],
        latest_release_at=now - timedelta(days=300),
        now=now,
    )
    assert abandoned["activity_status"] == "abandoned"


def test_weekly_rollup_spike_detection() -> None:
    now = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    commit_weeks = []
    for w in range(52):
        wk_dt = now - timedelta(days=(51 - w) * 7)
        total = 55 if w == 48 else 6
        commit_weeks.append({"week": int(wk_dt.timestamp()), "total": total})

    rollups = build_weekly_rollups([], [], commit_weeks, now=now)
    anomalies = [r for r in rollups if r["is_anomaly"]]
    assert len(anomalies) == 1
    assert "above 12-week baseline" in anomalies[0]["anomaly_reason"]
