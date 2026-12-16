"""Pure normalization layer converting raw GitHub payloads into domain dataclasses.

Zero SQLAlchemy or HTTP dependencies so normalization and downstream analytics
can be tested and evolved independently of persistence and API transport.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.analytics.scoring import (
    MAINTAINER_ASSOCIATIONS,
    IssueRecord,
    PRRecord,
    is_bot_login,
    is_external_association,
    is_starter_friendly_labels,
)


def _parse_iso_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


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
        ts = _parse_iso_dt(item.get(time_key))
        if ts:
            timestamps.append(ts)
    return min(timestamps) if timestamps else None


def _first_maintainer_timestamp(
    events: list[tuple[str | None, str, datetime]],
    author_login: str | None,
    contributors: dict[str, "NormalizedContributor"],
) -> datetime | None:
    """Return earliest timestamp from an actor verified as a repository maintainer."""
    timestamps: list[datetime] = []
    for actor, assoc, ts in events:
        if actor and author_login and actor.lower() == author_login.lower():
            continue
        if is_bot_login(actor):
            continue
        is_assoc_maint = assoc.upper() in MAINTAINER_ASSOCIATIONS
        is_role_maint = (
            bool(actor)
            and actor.lower() in contributors
            and contributors[actor.lower()].role == "maintainer"
        )
        if is_assoc_maint or is_role_maint:
            timestamps.append(ts)
    return min(timestamps) if timestamps else None


@dataclass
class NormalizedRepoMeta:
    """Normalized repository metadata."""

    github_id: int
    owner: str
    name: str
    full_name: str
    html_url: str
    description: str | None
    default_branch: str
    license_name: str | None
    topics: list[str]
    stars: int
    forks: int
    open_issues_count: int
    watchers_count: int
    primary_language: str | None
    languages: dict[str, int]
    latest_release_tag: str | None
    latest_release_at: datetime | None
    is_archived: bool = False
    pushed_at: datetime | None = None


@dataclass
class NormalizedContributor:
    """Normalized per-repository contributor summary with evidence-based role."""

    login: str
    github_id: int | None = None
    avatar_url: str | None = None
    is_bot: bool = False
    role: str = "external"
    role_method: str = "external_pr"
    role_confidence: str = "medium"
    commits_count: int = 0
    prs_opened: int = 0
    prs_merged: int = 0
    reviews_given: int = 0
    last_active_at: datetime | None = None
    _associations: set[str] = field(default_factory=set)
    _core_merges: int = 0


@dataclass
class NormalizedReview:
    """Normalized PR review event."""

    reviewer_login: str
    state: str
    submitted_at: datetime


@dataclass
class NormalizedPR:
    """Normalized pull request record."""

    github_number: int
    author_login: str | None
    author_association: str
    is_external: bool
    state: str
    title: str
    html_url: str
    additions: int
    deletions: int
    changed_files: int
    created_at: datetime
    first_response_at: datetime | None
    first_maintainer_response_at: datetime | None
    merged_at: datetime | None
    closed_at: datetime | None
    reviews: list[NormalizedReview] = field(default_factory=list)


@dataclass
class NormalizedIssue:
    """Normalized issue record with contention and readiness signals."""

    github_number: int
    author_login: str | None
    state: str
    title: str
    html_url: str
    labels: list[str]
    comments_count: int
    assignees_count: int
    has_linked_pr: bool
    maintainer_responded: bool
    is_starter_friendly: bool
    created_at: datetime
    first_response_at: datetime | None
    first_maintainer_response_at: datetime | None
    closed_at: datetime | None


@dataclass
class NormalizedSyncBundle:
    """Complete normalized repository snapshot ready for analytics and atomic persistence."""

    repo_meta: NormalizedRepoMeta
    contributors: dict[str, NormalizedContributor]
    pull_requests: list[NormalizedPR]
    issues: list[NormalizedIssue]
    commit_activity: list[dict[str, Any]]
    pr_records: list[PRRecord]
    issue_records: list[IssueRecord]
    recent_merged_titles: list[str]
    starter_issue_titles: list[str]
    evidence_links: list[dict[str, Any]]
    has_graphql_timing: bool
    was_truncated: bool


def _classify_contributor_role(
    c: NormalizedContributor,
    repo_owner: str,
) -> tuple[str, str, str]:
    """Determine contributor role, method, and confidence from combined signals.

    Historical committers without recent review/association evidence are explicitly
    tagged as `historical_committer` (low confidence) rather than active maintainers.
    """
    if c.is_bot:
        return "bot", "bot_pattern", "high"

    if c._associations & MAINTAINER_ASSOCIATIONS:
        return "maintainer", "github_association", "high"

    if c.login.lower() == repo_owner.lower():
        return "maintainer", "repo_owner", "high"

    if c.reviews_given >= 2 or c._core_merges >= 2:
        return "maintainer", "review_activity", "medium"

    if c.reviews_given == 1 and c.commits_count >= 5:
        return "maintainer", "review_and_commits", "medium"

    if c.commits_count > 0 and c.prs_opened == 0 and c.reviews_given == 0:
        return "historical_committer", "historical_commits", "low"

    if c.prs_opened > 0:
        return "external", "external_pr", "high"

    return "external", "inferred_default", "low"


def _extract_linked_pr_numbers(raw_prs: list[dict[str, Any]]) -> set[int]:
    """Detect issue numbers explicitly referenced in open/merged PR titles."""
    referenced: set[int] = set()
    for pr in raw_prs:
        state = str(pr.get("state", "")).upper()
        if state not in {"OPEN", "MERGED"}:
            continue
        title = str(pr.get("title", ""))
        for match in re.findall(r"#(\d+)", title):
            referenced.add(int(match))
    return referenced


def _issue_has_linked_pr(raw_issue: dict[str, Any], title_referenced_nums: set[int]) -> bool:
    """Return True only when an open/merged PullRequest is explicitly linked to the issue."""
    if int(raw_issue["number"]) in title_referenced_nums:
        return True
    timeline_nodes = (raw_issue.get("timelineItems") or {}).get("nodes") or []
    for node in timeline_nodes:
        typename = node.get("__typename")
        if typename == "ConnectedEvent":
            subj = node.get("subject") or {}
            if subj.get("__typename") == "PullRequest":
                pr_state = subj.get("state")
                if pr_state is None or str(pr_state).upper() in {"OPEN", "MERGED"}:
                    return True
        if typename == "CrossReferencedEvent":
            src = node.get("source") or {}
            if src.get("__typename") == "PullRequest" and str(src.get("state", "")).upper() in {
                "OPEN",
                "MERGED",
            }:
                return True
    return False


def normalize_sync_payload(
    *,
    bundle: dict[str, Any],
    raw_prs: list[dict[str, Any]],
    raw_issues: list[dict[str, Any]],
    has_graphql_timing: bool,
    was_truncated: bool,
    now: datetime | None = None,
) -> NormalizedSyncBundle:
    """Transform raw GitHub REST/GraphQL payloads into normalized domain structures."""
    ref_now = now or datetime.now(timezone.utc)
    repo_raw = bundle["repo"]
    latest_rel = bundle.get("latest_release")

    repo_meta = NormalizedRepoMeta(
        github_id=int(repo_raw["id"]),
        owner=repo_raw["owner"]["login"],
        name=repo_raw["name"],
        full_name=repo_raw["full_name"],
        html_url=repo_raw["html_url"],
        description=repo_raw.get("description"),
        default_branch=repo_raw.get("default_branch", "main"),
        license_name=(repo_raw.get("license") or {}).get("spdx_id"),
        topics=repo_raw.get("topics") or [],
        stars=int(repo_raw.get("stargazers_count", 0)),
        forks=int(repo_raw.get("forks_count", 0)),
        open_issues_count=int(repo_raw.get("open_issues_count", 0)),
        watchers_count=int(repo_raw.get("subscribers_count", 0)),
        primary_language=repo_raw.get("language"),
        languages=bundle.get("languages") or {},
        latest_release_tag=latest_rel.get("tag_name") if latest_rel else None,
        latest_release_at=(
            _parse_iso_dt(latest_rel.get("published_at")) if latest_rel else None
        ),
        is_archived=bool(repo_raw.get("archived", False)),
        pushed_at=_parse_iso_dt(repo_raw.get("pushed_at")),
    )

    contributors: dict[str, NormalizedContributor] = {}

    def get_or_add_contrib(
        login: str,
        avatar_url: str | None = None,
        github_id: int | None = None,
    ) -> NormalizedContributor:
        key = login.lower()
        existing = contributors.get(key)
        if existing:
            if avatar_url and not existing.avatar_url:
                existing.avatar_url = avatar_url
            if github_id and not existing.github_id:
                existing.github_id = github_id
            return existing
        obj = NormalizedContributor(
            login=login,
            github_id=github_id,
            avatar_url=avatar_url,
            is_bot=is_bot_login(login),
        )
        contributors[key] = obj
        return obj

    for rc in bundle.get("contributors") or []:
        login = rc.get("login")
        if not login:
            continue
        c = get_or_add_contrib(
            login,
            avatar_url=rc.get("avatar_url"),
            github_id=rc.get("id"),
        )
        c.commits_count = int(rc.get("contributions", 0))

    staged_prs: list[tuple[NormalizedPR, list[tuple[str | None, str, datetime]]]] = []
    recent_merged_titles: list[str] = []
    evidence_links: list[dict[str, Any]] = []

    for raw_pr in raw_prs:
        author_data = raw_pr.get("author") or {}
        author_login = author_data.get("login")
        author_obj = (
            get_or_add_contrib(author_login, avatar_url=author_data.get("avatarUrl"))
            if author_login
            else None
        )

        assoc = str(raw_pr.get("authorAssociation", "NONE") or "NONE").upper()
        is_ext = is_external_association(assoc)
        created_at = _parse_iso_dt(raw_pr.get("createdAt")) or ref_now
        merged_at = _parse_iso_dt(raw_pr.get("mergedAt"))
        closed_at = _parse_iso_dt(raw_pr.get("closedAt"))

        review_nodes = (raw_pr.get("reviews") or {}).get("nodes") or []
        comment_nodes = (raw_pr.get("comments") or {}).get("nodes") or []

        first_rev = _first_non_author_timestamp(review_nodes, author_login, "submittedAt")
        first_cmt = _first_non_author_timestamp(comment_nodes, author_login, "createdAt")
        candidates = [t for t in (first_rev, first_cmt) if t is not None]
        first_resp = min(candidates) if candidates else None

        response_events: list[tuple[str | None, str, datetime]] = []
        norm_reviews: list[NormalizedReview] = []

        for rev in review_nodes:
            rev_author = rev.get("author") or {}
            rev_login = rev_author.get("login")
            rev_assoc = str(rev.get("authorAssociation", "") or "").upper()
            sub_at = _parse_iso_dt(rev.get("submittedAt")) or created_at
            if rev_login:
                rev_c = get_or_add_contrib(rev_login, avatar_url=rev_author.get("avatarUrl"))
                if rev_assoc:
                    rev_c._associations.add(rev_assoc)
                norm_reviews.append(
                    NormalizedReview(
                        reviewer_login=rev_c.login,
                        state=str(rev.get("state", "COMMENTED")),
                        submitted_at=sub_at,
                    )
                )
                if not rev_c.is_bot and (
                    not author_obj or rev_c.login.lower() != author_obj.login.lower()
                ):
                    rev_c.reviews_given += 1
                    if not rev_c.last_active_at or sub_at > rev_c.last_active_at:
                        rev_c.last_active_at = sub_at
                response_events.append((rev_c.login, rev_assoc, sub_at))
            else:
                response_events.append((None, rev_assoc, sub_at))

        for cmt in comment_nodes:
            cmt_actor = (cmt.get("author") or {}).get("login")
            cmt_assoc = str(cmt.get("authorAssociation", "") or "").upper()
            cmt_ts = _parse_iso_dt(cmt.get("createdAt"))
            if cmt_ts:
                if cmt_actor and cmt_assoc in MAINTAINER_ASSOCIATIONS:
                    cmt_c = get_or_add_contrib(cmt_actor)
                    cmt_c._associations.add(cmt_assoc)
                response_events.append((cmt_actor, cmt_assoc, cmt_ts))

        state_str = str(raw_pr.get("state", "OPEN")).lower()
        title_str = str(raw_pr.get("title", ""))[:500]
        url_str = str(raw_pr.get("url", ""))
        pr_num = int(raw_pr["number"])

        if author_obj:
            author_obj._associations.add(assoc)
            author_obj.prs_opened += 1
            if merged_at:
                author_obj.prs_merged += 1
                if not is_ext:
                    author_obj._core_merges += 1
            if not author_obj.last_active_at or created_at > author_obj.last_active_at:
                author_obj.last_active_at = created_at

        if merged_at and len(recent_merged_titles) < 6:
            recent_merged_titles.append(title_str)
            if len(evidence_links) < 2:
                evidence_links.append(
                    {"kind": "pr", "number": pr_num, "title": title_str, "url": url_str}
                )

        staged_prs.append(
            (
                NormalizedPR(
                    github_number=pr_num,
                    author_login=author_obj.login if author_obj else None,
                    author_association=assoc,
                    is_external=is_ext,
                    state=state_str,
                    title=title_str,
                    html_url=url_str,
                    additions=int(raw_pr.get("additions", 0) or 0),
                    deletions=int(raw_pr.get("deletions", 0) or 0),
                    changed_files=int(raw_pr.get("changedFiles", 0) or 0),
                    created_at=created_at,
                    first_response_at=first_resp,
                    first_maintainer_response_at=None,
                    merged_at=merged_at,
                    closed_at=closed_at,
                    reviews=norm_reviews,
                ),
                response_events,
            )
        )

    # Finalize contributor role classification BEFORE evaluating maintainer response timestamps
    for c in contributors.values():
        role, method, conf = _classify_contributor_role(c, repo_meta.owner)
        c.role = role
        c.role_method = method
        c.role_confidence = conf

    pull_requests: list[NormalizedPR] = []
    pr_records: list[PRRecord] = []
    for npr, resp_events in staged_prs:
        maint_ts = _first_maintainer_timestamp(resp_events, npr.author_login, contributors)
        npr.first_maintainer_response_at = maint_ts
        pull_requests.append(npr)

        author_bot = (
            contributors[npr.author_login.lower()].is_bot
            if npr.author_login and npr.author_login.lower() in contributors
            else False
        )
        pr_records.append(
            PRRecord(
                created_at=npr.created_at,
                first_response_at=npr.first_response_at,
                first_maintainer_response_at=maint_ts,
                merged_at=npr.merged_at,
                closed_at=npr.closed_at,
                state=npr.state,
                is_external=npr.is_external,
                is_bot=author_bot,
                author_login=npr.author_login,
                author_association=npr.author_association,
            )
        )

    title_referenced_nums = _extract_linked_pr_numbers(raw_prs)
    issues: list[NormalizedIssue] = []
    issue_records: list[IssueRecord] = []
    starter_issue_titles: list[str] = []

    for raw_issue in raw_issues:
        author_data = raw_issue.get("author") or {}
        author_login = author_data.get("login")
        author_obj = (
            get_or_add_contrib(author_login, avatar_url=author_data.get("avatarUrl"))
            if author_login
            else None
        )
        labels = [
            lbl["name"]
            for lbl in ((raw_issue.get("labels") or {}).get("nodes") or [])
            if lbl.get("name")
        ]
        starter = is_starter_friendly_labels(labels)
        created_at = _parse_iso_dt(raw_issue.get("createdAt")) or ref_now
        closed_at = _parse_iso_dt(raw_issue.get("closedAt"))
        cmt_conn = raw_issue.get("comments") or {}
        cmt_nodes = cmt_conn.get("nodes") or []
        first_resp = _first_non_author_timestamp(cmt_nodes, author_login, "createdAt")

        issue_events: list[tuple[str | None, str, datetime]] = []
        for cmt in cmt_nodes:
            actor = (cmt.get("author") or {}).get("login")
            assoc = str(cmt.get("authorAssociation", "") or "").upper()
            ts = _parse_iso_dt(cmt.get("createdAt"))
            if ts:
                issue_events.append((actor, assoc, ts))

        first_maint_resp = _first_maintainer_timestamp(issue_events, author_login, contributors)
        maintainer_responded = first_maint_resp is not None

        state_str = str(raw_issue.get("state", "OPEN")).lower()
        assignees_count = int(((raw_issue.get("assignees") or {}).get("totalCount")) or 0)
        has_linked_pr = _issue_has_linked_pr(raw_issue, title_referenced_nums)

        iss_num = int(raw_issue["number"])
        iss_title = str(raw_issue.get("title", ""))[:500]
        iss_url = str(raw_issue.get("url", ""))

        if state_str == "open" and starter and len(starter_issue_titles) < 5:
            starter_issue_titles.append(iss_title)
            if len(evidence_links) < 4:
                evidence_links.append(
                    {"kind": "issue", "number": iss_num, "title": iss_title, "url": iss_url}
                )

        issues.append(
            NormalizedIssue(
                github_number=iss_num,
                author_login=author_obj.login if author_obj else None,
                state=state_str,
                title=iss_title,
                html_url=iss_url,
                labels=labels,
                comments_count=int(cmt_conn.get("totalCount", 0) or 0),
                assignees_count=assignees_count,
                has_linked_pr=has_linked_pr,
                maintainer_responded=maintainer_responded,
                is_starter_friendly=starter,
                created_at=created_at,
                first_response_at=first_resp,
                first_maintainer_response_at=first_maint_resp,
                closed_at=closed_at,
            )
        )
        issue_records.append(
            IssueRecord(
                created_at=created_at,
                first_response_at=first_resp,
                first_maintainer_response_at=first_maint_resp,
                closed_at=closed_at,
                state=state_str,
                is_starter_friendly=starter,
                is_bot=author_obj.is_bot if author_obj else False,
            )
        )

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

    return NormalizedSyncBundle(
        repo_meta=repo_meta,
        contributors=contributors,
        pull_requests=pull_requests,
        issues=issues,
        commit_activity=bundle.get("commit_activity") or [],
        pr_records=pr_records,
        issue_records=issue_records,
        recent_merged_titles=recent_merged_titles,
        starter_issue_titles=starter_issue_titles,
        evidence_links=evidence_links[:4],
        has_graphql_timing=has_graphql_timing,
        was_truncated=was_truncated,
    )
