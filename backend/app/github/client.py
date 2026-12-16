"""Async GitHub REST and GraphQL client with rate-limit awareness and pagination."""

import asyncio
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import get_settings

GITHUB_REST_BASE = "https://api.github.com"
GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"

PULL_REQUESTS_QUERY = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(
      first: 50,
      after: $cursor,
      orderBy: {field: CREATED_AT, direction: DESC}
    ) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        number
        title
        url
        state
        authorAssociation
        additions
        deletions
        changedFiles
        createdAt
        mergedAt
        closedAt
        author {
          login
          avatarUrl
        }
        reviews(first: 20) {
          nodes {
            state
            submittedAt
            authorAssociation
            author {
              login
              avatarUrl
            }
          }
        }
        comments(first: 10) {
          nodes {
            createdAt
            authorAssociation
            author {
              login
            }
          }
        }
      }
    }
  }
}
"""

ISSUES_QUERY = """
query($owner: String!, $name: String!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    issues(
      first: 50,
      after: $cursor,
      orderBy: {field: CREATED_AT, direction: DESC}
    ) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        number
        title
        url
        state
        createdAt
        closedAt
        author {
          login
          avatarUrl
        }
        labels(first: 10) {
          nodes {
            name
          }
        }
        assignees(first: 3) {
          totalCount
        }
        comments(first: 10) {
          totalCount
          nodes {
            createdAt
            authorAssociation
            author {
              login
            }
          }
        }
        timelineItems(first: 10, itemTypes: [CROSS_REFERENCED_EVENT, CONNECTED_EVENT]) {
          nodes {
            __typename
            ... on CrossReferencedEvent {
              source {
                __typename
                ... on PullRequest {
                  state
                }
              }
            }
            ... on ConnectedEvent {
              subject {
                __typename
                ... on PullRequest {
                  state
                }
              }
            }
          }
        }
      }
    }
  }
}
"""


class GitHubAPIError(Exception):
    """Raised when GitHub API returns a handled error."""

    def __init__(self, message: str, status_code: int = 500) -> None:
        super().__init__(message)
        self.status_code = status_code


def parse_gh_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 GitHub timestamp string into UTC datetime."""
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class GitHubClient:
    """Thin async wrapper around GitHub REST v3 and GraphQL v4 APIs."""

    def __init__(self, access_token: str | None = None) -> None:
        settings = get_settings()
        self.token = access_token or settings.github_fallback_token or None
        self.rate_limit_remaining: int | None = None
        self.rate_limit_reset_at: datetime | None = None
        self.last_sync_truncated: bool = False
        self.has_graphql_timing: bool = bool(self.token)

        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "GitQuest-OSS-Intelligence/0.2",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        self._client = httpx.AsyncClient(
            headers=headers,
            timeout=25.0,
            follow_redirects=True,
        )

    async def __aenter__(self) -> "GitHubClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self._client.aclose()

    def _track_rate_limit(self, response: httpx.Response) -> None:
        rem = response.headers.get("X-RateLimit-Remaining")
        rst = response.headers.get("X-RateLimit-Reset")
        if rem is not None and rem.isdigit():
            self.rate_limit_remaining = int(rem)
        if rst is not None and rst.isdigit():
            self.rate_limit_reset_at = datetime.fromtimestamp(int(rst), tz=timezone.utc)

    def _low_quota_stop(self) -> bool:
        """Stop extra pagination pages early if remaining API quota is critically low."""
        threshold = 25 if self.token else 5
        return self.rate_limit_remaining is not None and self.rate_limit_remaining <= threshold

    def _raise_for_status(self, response: httpx.Response) -> None:
        self._track_rate_limit(response)
        if response.status_code == 404:
            raise GitHubAPIError("Repository not found on GitHub.", status_code=404)
        if response.status_code in (403, 429):
            if self.rate_limit_remaining == 0 or response.status_code == 429:
                reset_str = (
                    f" Resets at {self.rate_limit_reset_at.strftime('%H:%M UTC')}."
                    if self.rate_limit_reset_at
                    else ""
                )
                raise GitHubAPIError(
                    "GitHub API rate limit reached."
                    + reset_str
                    + " Sign in with GitHub OAuth or add a session PAT for a 5,000 req/hr quota.",
                    status_code=429,
                )
            raise GitHubAPIError(
                f"GitHub API access denied ({response.status_code}).",
                status_code=response.status_code,
            )
        if response.status_code == 401:
            raise GitHubAPIError("GitHub token is invalid or expired.", status_code=401)
        if response.status_code >= 400:
            raise GitHubAPIError(
                f"GitHub API error {response.status_code}: {response.text[:200]}",
                status_code=response.status_code,
            )

    async def get_rest(self, path: str, params: dict[str, Any] | None = None) -> Any:
        """Perform a GET request against the GitHub REST API with transient-stream retry."""
        last_exc: Exception | None = None
        for attempt in range(2):
            try:
                resp = await self._client.get(f"{GITHUB_REST_BASE}{path}", params=params)
                self._raise_for_status(resp)
                return resp.json()
            except (httpx.RemoteProtocolError, httpx.ReadTimeout) as exc:
                last_exc = exc
                if attempt == 0:
                    await asyncio.sleep(0.8)
                    continue
                raise GitHubAPIError(
                    f"Transient GitHub connection error while fetching {path}: {exc}",
                    status_code=502,
                ) from exc
        raise GitHubAPIError(f"GitHub request failed: {last_exc}", status_code=502)

    async def fetch_repo_bundle(self, owner: str, name: str) -> dict[str, Any]:
        """Fetch repo metadata, languages, latest release, and weekly commit activity."""
        repo = await self.get_rest(f"/repos/{owner}/{name}")
        languages = await self.get_rest(f"/repos/{owner}/{name}/languages")

        latest_release = None
        try:
            releases = await self.get_rest(
                f"/repos/{owner}/{name}/releases", params={"per_page": 1}
            )
            if isinstance(releases, list) and releases:
                latest_release = releases[0]
        except GitHubAPIError:
            latest_release = None

        commit_activity: list[dict[str, Any]] = []
        for attempt in range(3):
            resp = await self._client.get(
                f"{GITHUB_REST_BASE}/repos/{owner}/{name}/stats/commit_activity"
            )
            self._track_rate_limit(resp)
            if resp.status_code == 202:
                await asyncio.sleep(1.5 * (attempt + 1))
                continue
            if resp.status_code == 200:
                payload = resp.json()
                if isinstance(payload, list):
                    commit_activity = payload
                break
            break

        contributors: list[dict[str, Any]] = []
        try:
            contrib_resp = await self.get_rest(
                f"/repos/{owner}/{name}/contributors", params={"per_page": 50}
            )
            if isinstance(contrib_resp, list):
                contributors = contrib_resp
        except GitHubAPIError:
            contributors = []

        return {
            "repo": repo,
            "languages": languages if isinstance(languages, dict) else {},
            "latest_release": latest_release,
            "commit_activity": commit_activity,
            "contributors": contributors,
        }

    async def graphql(self, query: str, variables: dict[str, Any]) -> dict[str, Any]:
        """Execute a GraphQL query (requires an OAuth or PAT token)."""
        if not self.token:
            raise GitHubAPIError(
                "GitHub GraphQL requires authentication. Using REST fallback.",
                status_code=401,
            )
        resp = await self._client.post(
            GITHUB_GRAPHQL_URL, json={"query": query, "variables": variables}
        )
        self._raise_for_status(resp)
        body = resp.json()
        if "errors" in body and body["errors"]:
            msg = body["errors"][0].get("message", "GraphQL error")
            raise GitHubAPIError(msg, status_code=400)
        return body.get("data", {})

    async def fetch_pull_requests(
        self, owner: str, name: str, since_dt: datetime, max_items: int = 300
    ) -> list[dict[str, Any]]:
        """Fetch recent PRs within window via GraphQL, falling back to paginated REST."""
        if self.token:
            return await self._fetch_prs_graphql(owner, name, since_dt, max_items)
        return await self._fetch_prs_rest_fallback(owner, name, since_dt, min(max_items, 200))

    async def _fetch_prs_graphql(
        self, owner: str, name: str, since_dt: datetime, max_items: int
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        cursor: str | None = None
        while len(results) < max_items:
            if self._low_quota_stop():
                self.last_sync_truncated = True
                break
            data = await self.graphql(
                PULL_REQUESTS_QUERY, {"owner": owner, "name": name, "cursor": cursor}
            )
            conn = (data.get("repository") or {}).get("pullRequests") or {}
            nodes = conn.get("nodes") or []
            if not nodes:
                break
            reached_cutoff = False
            for node in nodes:
                created_at = parse_gh_datetime(node.get("createdAt"))
                if created_at and created_at < since_dt:
                    reached_cutoff = True
                    break
                results.append(node)
                if len(results) >= max_items:
                    self.last_sync_truncated = bool(
                        (conn.get("pageInfo") or {}).get("hasNextPage")
                    )
                    break
            if reached_cutoff or not (conn.get("pageInfo") or {}).get("hasNextPage"):
                break
            cursor = conn["pageInfo"]["endCursor"]
        return results

    async def _fetch_prs_rest_fallback(
        self, owner: str, name: str, since_dt: datetime, max_items: int
    ) -> list[dict[str, Any]]:
        """Paginated REST fallback for unauthenticated public repo scans."""
        normalized: list[dict[str, Any]] = []
        page = 1
        while len(normalized) < max_items and page <= 3:
            if self._low_quota_stop():
                self.last_sync_truncated = True
                break
            raw_prs = await self.get_rest(
                f"/repos/{owner}/{name}/pulls",
                params={
                    "state": "all",
                    "sort": "created",
                    "direction": "desc",
                    "per_page": 100,
                    "page": page,
                },
            )
            if not isinstance(raw_prs, list) or not raw_prs:
                break
            reached_cutoff = False
            for pr in raw_prs:
                created = parse_gh_datetime(pr.get("created_at"))
                if created and created < since_dt:
                    reached_cutoff = True
                    break
                user = pr.get("user") or {}
                normalized.append(
                    {
                        "number": pr["number"],
                        "title": pr["title"],
                        "url": pr["html_url"],
                        "state": "MERGED" if pr.get("merged_at") else pr["state"].upper(),
                        "authorAssociation": pr.get("author_association", "NONE"),
                        "additions": 0,
                        "deletions": 0,
                        "changedFiles": 0,
                        "createdAt": pr.get("created_at"),
                        "mergedAt": pr.get("merged_at"),
                        "closedAt": pr.get("closed_at"),
                        "author": {
                            "login": user.get("login"),
                            "avatarUrl": user.get("avatar_url"),
                        }
                        if user.get("login")
                        else None,
                        "reviews": {"nodes": []},
                        "comments": {"nodes": []},
                    }
                )
                if len(normalized) >= max_items:
                    self.last_sync_truncated = True
                    break
            if reached_cutoff or len(raw_prs) < 100:
                break
            page += 1
        return normalized

    async def fetch_issues(
        self, owner: str, name: str, since_dt: datetime, max_items: int = 250
    ) -> list[dict[str, Any]]:
        """Fetch recent issues within window via GraphQL, falling back to paginated REST."""
        if self.token:
            return await self._fetch_issues_graphql(owner, name, since_dt, max_items)
        return await self._fetch_issues_rest_fallback(owner, name, since_dt, min(max_items, 200))

    async def _fetch_issues_graphql(
        self, owner: str, name: str, since_dt: datetime, max_items: int
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        cursor: str | None = None
        while len(results) < max_items:
            if self._low_quota_stop():
                self.last_sync_truncated = True
                break
            data = await self.graphql(
                ISSUES_QUERY, {"owner": owner, "name": name, "cursor": cursor}
            )
            conn = (data.get("repository") or {}).get("issues") or {}
            nodes = conn.get("nodes") or []
            if not nodes:
                break
            reached_cutoff = False
            for node in nodes:
                created_at = parse_gh_datetime(node.get("createdAt"))
                if created_at and created_at < since_dt:
                    reached_cutoff = True
                    break
                results.append(node)
                if len(results) >= max_items:
                    self.last_sync_truncated = bool(
                        (conn.get("pageInfo") or {}).get("hasNextPage")
                    )
                    break
            if reached_cutoff or not (conn.get("pageInfo") or {}).get("hasNextPage"):
                break
            cursor = conn["pageInfo"]["endCursor"]
        return results

    async def _fetch_issues_rest_fallback(
        self, owner: str, name: str, since_dt: datetime, max_items: int
    ) -> list[dict[str, Any]]:
        normalized: list[dict[str, Any]] = []
        page = 1
        while len(normalized) < max_items and page <= 3:
            if self._low_quota_stop():
                self.last_sync_truncated = True
                break
            raw_items = await self.get_rest(
                f"/repos/{owner}/{name}/issues",
                params={
                    "state": "all",
                    "sort": "created",
                    "direction": "desc",
                    "per_page": 100,
                    "page": page,
                },
            )
            if not isinstance(raw_items, list) or not raw_items:
                break
            reached_cutoff = False
            for item in raw_items:
                if "pull_request" in item:
                    continue
                created = parse_gh_datetime(item.get("created_at"))
                if created and created < since_dt:
                    reached_cutoff = True
                    break
                user = item.get("user") or {}
                normalized.append(
                    {
                        "number": item["number"],
                        "title": item["title"],
                        "url": item["html_url"],
                        "state": item["state"].upper(),
                        "createdAt": item.get("created_at"),
                        "closedAt": item.get("closed_at"),
                        "author": {
                            "login": user.get("login"),
                            "avatarUrl": user.get("avatar_url"),
                        }
                        if user.get("login")
                        else None,
                        "labels": {
                            "nodes": [{"name": lbl["name"]} for lbl in (item.get("labels") or [])]
                        },
                        "assignees": {
                            "totalCount": len(item.get("assignees") or [])
                            or (1 if item.get("assignee") else 0)
                        },
                        "comments": {"totalCount": item.get("comments", 0), "nodes": []},
                        "timelineItems": {"nodes": []},
                    }
                )
                if len(normalized) >= max_items:
                    self.last_sync_truncated = True
                    break
            if reached_cutoff or len(raw_items) < 100:
                break
            page += 1
        return normalized
