"""Idempotent demo seed data for showcase OSS repositories on initial startup."""

import random
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analytics.scoring import (
    IssueRecord,
    PRRecord,
    build_grounded_brief,
    build_weekly_rollups,
    compute_health_assessment,
)
from app.db.models import (
    Contributor,
    Issue,
    PRReview,
    PullRequest,
    RepoContributor,
    Repository,
    WeeklyActivityRollup,
)


async def seed_demo_repositories_if_empty(session: AsyncSession) -> None:
    """Populate representative OSS showcase repos across all 4 health states if DB is empty."""
    count_res = await session.execute(select(func.count(Repository.id)))
    if (count_res.scalar() or 0) > 0:
        return

    now = datetime.now(timezone.utc)
    rng = random.Random(42)

    specs = [
        {
            "github_id": 160919119,
            "owner": "fastapi",
            "name": "fastapi",
            "description": "FastAPI framework, high performance, easy to learn, fast to code, ready for production",
            "primary_language": "Python",
            "languages": {"Python": 1950000, "Shell": 14000, "Dockerfile": 4200},
            "stars": 81500,
            "forks": 6950,
            "open_issues_count": 320,
            "topics": ["python", "fastapi", "openapi", "pydantic", "async"],
            "release_tag": "0.115.6",
            "release_days_ago": 9,
            "maintainers": ["tiangolo", "Kludex", "adriangb", "patrick91"],
            "externals": ["alex-dev", "nina-oss", "devon-py", "kiran-ml", "sara-cloud", "lucas-b"],
            "weekly_commit_base": 18,
            "ext_merge_prob": 0.72,
            "ext_resp_hours": (6, 36),
            "pr_count": 48,
            "issue_count": 32,
            "recent_only": True,
            "starter_issues": [
                "Docs: Clarify lifespan events with background tasks example",
                "Test: Add edge-case validation test for nested UploadFile models",
                "Typing: Improve Annotated Query parameter generic inference",
            ],
        },
        {
            "github_id": 257485422,
            "owner": "vitejs",
            "name": "vite",
            "description": "Next generation frontend tooling. It's fast!",
            "primary_language": "TypeScript",
            "languages": {"TypeScript": 2650000, "JavaScript": 190000, "CSS": 38000},
            "stars": 71200,
            "forks": 6450,
            "open_issues_count": 410,
            "topics": ["vite", "frontend", "bundler", "esm", "typescript"],
            "release_tag": "v6.0.3",
            "release_days_ago": 5,
            "maintainers": ["yyx990803", "patak-dev", "sapphi-red", "bluwy", "sodatea"],
            "externals": ["maya-ts", "omar-web", "chen-ui", "elena-js", "samir-dx"],
            "weekly_commit_base": 28,
            "ext_merge_prob": 0.78,
            "ext_resp_hours": (3, 24),
            "pr_count": 56,
            "issue_count": 36,
            "recent_only": True,
            "starter_issues": [
                "feat(cli): Warn when deprecated CSS preprocessor option is detected",
                "docs: Add migration note for Environment API plugin hooks",
                "fix(hmr): Preserve query hash on CSS module reload",
            ],
        },
        {
            "github_id": 888000222,
            "owner": "core-utils",
            "name": "stable-toml",
            "description": "Mature zero-dependency TOML parser with clean backlog and responsive security patches",
            "primary_language": "Rust",
            "languages": {"Rust": 640000, "Shell": 8500},
            "stars": 6800,
            "forks": 310,
            "open_issues_count": 7,
            "topics": ["rust", "toml", "parser", "mature"],
            "release_tag": "v2.1.0",
            "release_days_ago": 110,
            "maintainers": ["alice-rs", "ben-core"],
            "externals": ["hana-dev", "leo-rust"],
            "weekly_commit_base": 0,
            "ext_merge_prob": 0.75,
            "ext_resp_hours": (12, 48),
            "pr_count": 10,
            "issue_count": 10,
            "recent_only": False,
            "force_status": "stable",
            "starter_issues": [
                "Docs: Add MSRV policy badge and examples for custom date decoding",
            ],
        },
        {
            "github_id": 777000333,
            "owner": "async-tools",
            "name": "queue-kit",
            "description": "Task queue wrapper experiencing single-maintainer bottleneck and growing unreviewed PRs",
            "primary_language": "Go",
            "languages": {"Go": 510000, "Makefile": 4200},
            "stars": 3900,
            "forks": 420,
            "open_issues_count": 64,
            "topics": ["go", "queue", "workers"],
            "release_tag": "v0.9.4",
            "release_days_ago": 220,
            "maintainers": ["solo-gopher"],
            "externals": ["tara-go", "nico-be", "raj-sys", "lin-cloud"],
            "weekly_commit_base": 1,
            "ext_merge_prob": 0.25,
            "ext_resp_hours": (190, 420),
            "pr_count": 16,
            "issue_count": 18,
            "recent_only": False,
            "force_status": "at_risk",
            "starter_issues": [
                "Add context cancellation unit test for RetryQueue",
            ],
        },
        {
            "github_id": 999000111,
            "owner": "legacy-ui",
            "name": "classic-grid",
            "description": "Legacy data grid component for older React applications (stalled maintenance & unanswered backlog)",
            "primary_language": "JavaScript",
            "languages": {"JavaScript": 480000, "CSS": 95000},
            "stars": 4200,
            "forks": 610,
            "open_issues_count": 185,
            "topics": ["react", "table", "grid"],
            "release_tag": "v1.4.2",
            "release_days_ago": 410,
            "maintainers": ["solo-author"],
            "externals": ["hopeful-dev", "patch-hunter", "bug-fixer"],
            "weekly_commit_base": 0,
            "ext_merge_prob": 0.0,
            "ext_resp_hours": (240, 720),
            "pr_count": 12,
            "issue_count": 18,
            "recent_only": False,
            "force_status": "abandoned",
            "starter_issues": [
                "React 19 peer dependency compatibility fix",
            ],
        },
    ]

    contrib_cache: dict[str, Contributor] = {}

    async def get_contrib(login: str) -> Contributor:
        if login in contrib_cache:
            return contrib_cache[login]
        res = await session.execute(select(Contributor).where(Contributor.login == login))
        existing = res.scalar_one_or_none()
        if existing:
            contrib_cache[login] = existing
            return existing
        c = Contributor(
            login=login,
            avatar_url=f"https://avatars.githubusercontent.com/{login}",
            is_bot=False,
        )
        session.add(c)
        await session.flush()
        contrib_cache[login] = c
        return c

    for spec in specs:
        release_at = now - timedelta(days=spec["release_days_ago"])
        repo = Repository(
            github_id=spec["github_id"],
            owner=spec["owner"],
            name=spec["name"],
            full_name=f"{spec['owner']}/{spec['name']}",
            description=spec["description"],
            html_url=f"https://github.com/{spec['owner']}/{spec['name']}",
            default_branch="main",
            license_name="MIT",
            topics_json=spec["topics"],
            stars=spec["stars"],
            forks=spec["forks"],
            open_issues_count=spec["open_issues_count"],
            watchers_count=int(spec["stars"] * 0.04),
            primary_language=spec["primary_language"],
            languages_json=spec["languages"],
            latest_release_tag=spec["release_tag"],
            latest_release_at=release_at,
            sync_window_days=365,
            last_synced_at=now,
        )
        session.add(repo)
        await session.flush()

        commit_weeks: list[dict[str, int]] = []
        base = spec["weekly_commit_base"]
        for w in range(52):
            wk_dt = now - timedelta(days=(51 - w) * 7)
            if spec.get("force_status") in {"stable", "abandoned"}:
                total = 2 if (spec.get("force_status") == "stable" and w in {20, 35}) else 0
            elif base <= 2:
                total = 1 if w < 22 and w % 3 == 0 else 0
            else:
                total = max(2, base + rng.randint(-6, 8))
                if w == 46:
                    total = base * 3
            commit_weeks.append({"week": int(wk_dt.timestamp()), "total": total})

        maintainers = [await get_contrib(m) for m in spec["maintainers"]]
        externals = [await get_contrib(e) for e in spec["externals"]]
        all_contribs = {
            c.id: {
                "obj": c,
                "role": "maintainer",
                "commits": 0,
                "opened": 0,
                "merged": 0,
                "reviews": 0,
                "last": None,
            }
            for c in maintainers
        }
        for c in externals:
            all_contribs[c.id] = {
                "obj": c,
                "role": "external",
                "commits": 0,
                "opened": 0,
                "merged": 0,
                "reviews": 0,
                "last": None,
            }

        for idx, m in enumerate(maintainers):
            all_contribs[m.id]["commits"] = (max(base, 4) * 16) // (idx + 1) + 12

        pr_records: list[PRRecord] = []
        recent_titles: list[str] = []
        evidence_links: list[dict[str, object]] = []

        for i in range(spec["pr_count"]):
            is_ext = i % 2 == 0
            author = rng.choice(externals if is_ext else maintainers)
            days_ago = rng.randint(2, 240) if spec.get("recent_only") else rng.randint(95, 340)
            created_at = now - timedelta(days=days_ago)

            force_st = spec.get("force_status")
            if force_st == "abandoned":
                resp_h = None
                merged = False
            elif force_st == "at_risk" and is_ext and i % 3 != 0:
                resp_h = None
                merged = False
            elif is_ext:
                resp_h = rng.uniform(*spec["ext_resp_hours"])
                merged = rng.random() < spec["ext_merge_prob"]
            else:
                resp_h = rng.uniform(2, 18)
                merged = rng.random() < 0.9

            first_resp = created_at + timedelta(hours=resp_h) if resp_h is not None else None
            merged_at = (
                first_resp + timedelta(hours=rng.uniform(4, 36))
                if (merged and first_resp)
                else None
            )
            closed_at = merged_at or (
                created_at + timedelta(days=20)
                if not merged and days_ago > 40 and force_st != "at_risk"
                else None
            )
            state = "merged" if merged_at else ("closed" if closed_at else "open")
            assoc = (
                ("FIRST_TIME_CONTRIBUTOR" if i % 4 == 0 else "CONTRIBUTOR")
                if is_ext
                else "MEMBER"
            )

            title = (
                f"feat: Enhance {spec['name']} module #{100 + i}"
                if not is_ext
                else f"fix: Community patch for edge case #{100 + i}"
            )
            pr_url = f"https://github.com/{repo.full_name}/pull/{100 + i}"
            pr = PullRequest(
                repository_id=repo.id,
                github_number=100 + i,
                author_id=author.id,
                author_association=assoc,
                is_external=is_ext,
                state=state,
                title=title,
                html_url=pr_url,
                additions=rng.randint(15, 220),
                deletions=rng.randint(4, 90),
                changed_files=rng.randint(1, 9),
                created_at=created_at,
                first_response_at=first_resp,
                first_maintainer_response_at=first_resp,
                merged_at=merged_at,
                closed_at=closed_at,
            )
            session.add(pr)
            await session.flush()

            if merged_at and len(recent_titles) < 5:
                recent_titles.append(title)
                if len(evidence_links) < 2:
                    evidence_links.append(
                        {"kind": "pr", "number": 100 + i, "title": title, "url": pr_url}
                    )

            st = all_contribs[author.id]
            st["opened"] += 1
            if merged_at:
                st["merged"] += 1
            if not st["last"] or created_at > st["last"]:
                st["last"] = created_at

            if first_resp:
                rev_candidates = [m for m in maintainers if m.id != author.id] or maintainers
                reviewer = rng.choice(rev_candidates)
                session.add(
                    PRReview(
                        pull_request_id=pr.id,
                        reviewer_id=reviewer.id,
                        state="APPROVED" if merged_at else "COMMENTED",
                        submitted_at=first_resp,
                    )
                )
                if reviewer.id != author.id:
                    all_contribs[reviewer.id]["reviews"] += 1

            pr_records.append(
                PRRecord(
                    created_at=created_at,
                    first_response_at=first_resp,
                    first_maintainer_response_at=first_resp,
                    merged_at=merged_at,
                    closed_at=closed_at,
                    state=state,
                    is_external=is_ext,
                    is_bot=False,
                    author_login=author.login,
                    author_association=assoc,
                )
            )

        issue_records: list[IssueRecord] = []
        for j in range(spec["issue_count"]):
            is_starter = j < len(spec["starter_issues"])
            title = (
                spec["starter_issues"][j]
                if is_starter
                else f"Bug/Question: Behavior report #{500 + j}"
            )
            days_ago = rng.randint(3, 180)
            created_at = now - timedelta(days=days_ago)
            force_st = spec.get("force_status")
            if force_st == "abandoned":
                is_open = True
                first_resp = None
                closed_at = None
            elif force_st == "at_risk":
                is_open = j % 3 != 0
                first_resp = created_at + timedelta(days=10) if not is_open else None
                closed_at = None if is_open else created_at + timedelta(days=16)
            else:
                is_open = is_starter or (j % 4 == 0)
                first_resp = created_at + timedelta(hours=rng.uniform(4, 36))
                closed_at = None if is_open else created_at + timedelta(days=rng.randint(2, 16))

            labels = ["good first issue", "help wanted"] if is_starter else ["bug", "triage"]
            issue_url = f"https://github.com/{repo.full_name}/issues/{500 + j}"

            session.add(
                Issue(
                    repository_id=repo.id,
                    github_number=500 + j,
                    author_id=rng.choice(externals).id,
                    state="open" if is_open else "closed",
                    title=title,
                    html_url=issue_url,
                    labels_json=labels,
                    comments_count=rng.randint(1, 4) if first_resp else 0,
                    assignees_count=1 if (is_open and j == 1) else 0,
                    has_linked_pr=bool(is_open and j == 2),
                    maintainer_responded=bool(first_resp is not None),
                    is_starter_friendly=is_starter,
                    created_at=created_at,
                    first_response_at=first_resp,
                    first_maintainer_response_at=first_resp,
                    closed_at=closed_at,
                )
            )
            if is_starter and is_open and len(evidence_links) < 4:
                evidence_links.append(
                    {"kind": "issue", "number": 500 + j, "title": title, "url": issue_url}
                )
            issue_records.append(
                IssueRecord(
                    created_at=created_at,
                    first_response_at=first_resp,
                    first_maintainer_response_at=first_resp,
                    closed_at=closed_at,
                    state="open" if is_open else "closed",
                    is_starter_friendly=is_starter,
                    is_bot=False,
                )
            )

        human_weights: list[int] = []
        maintainer_weights: list[int] = []
        review_counts: list[int] = []
        for cid, st in all_contribs.items():
            session.add(
                RepoContributor(
                    repository_id=repo.id,
                    contributor_id=cid,
                    role=st["role"],
                    role_method="github_association" if st["role"] == "maintainer" else "external_pr",
                    role_confidence="high",
                    commits_count=st["commits"],
                    prs_opened=st["opened"],
                    prs_merged=st["merged"],
                    reviews_given=st["reviews"],
                    last_active_at=st["last"] or now - timedelta(days=30),
                )
            )
            w = st["merged"] * 3 + st["reviews"] * 2 + min(st["commits"], 50)
            if w > 0:
                human_weights.append(w)
                if st["role"] == "maintainer":
                    maintainer_weights.append(w)
            if st["reviews"] > 0:
                review_counts.append(st["reviews"])

        rollups = build_weekly_rollups(pr_records, issue_records, commit_weeks, now=now)
        for r in rollups:
            session.add(WeeklyActivityRollup(repository_id=repo.id, **r))

        assessment = compute_health_assessment(
            prs=pr_records,
            issues=issue_records,
            rollups=rollups,
            contributor_weights=human_weights,
            latest_release_at=release_at,
            maintainer_weights=maintainer_weights,
            review_counts=review_counts,
            open_issues_count=spec["open_issues_count"],
            has_graphql_timing=True,
            was_truncated=False,
            now=now,
        )
        assessment["oss_metrics"]["evidence_links"] = evidence_links[:4]
        repo.health_score = assessment["health_score"]
        repo.health_breakdown_json = assessment["health_breakdown"]
        repo.oss_metrics_json = assessment["oss_metrics"]
        repo.activity_status = assessment["activity_status"]
        repo.bus_factor = assessment["bus_factor"]
        repo.ai_summary = build_grounded_brief(
            full_name=repo.full_name,
            primary_language=repo.primary_language,
            assessment=assessment,
            recent_pr_titles=recent_titles,
            starter_issue_titles=spec["starter_issues"],
            evidence_links=evidence_links[:4],
        )

    await session.commit()
