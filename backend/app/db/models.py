"""SQLAlchemy ORM models for GitQuest repository intelligence."""

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utcnow() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


class User(Base):
    """Authenticated GitHub user."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    github_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    login: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    access_token_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Repository(Base):
    """Tracked GitHub repository with computed health & OSS readiness summary."""

    __tablename__ = "repositories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    github_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    owner: Mapped[str] = mapped_column(String(100), index=True)
    name: Mapped[str] = mapped_column(String(150), index=True)
    full_name: Mapped[str] = mapped_column(String(260), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    html_url: Mapped[str] = mapped_column(String(500))
    default_branch: Mapped[str] = mapped_column(String(100), default="main")
    license_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    topics_json: Mapped[list[str]] = mapped_column(JSON, default=list)

    stars: Mapped[int] = mapped_column(Integer, default=0)
    forks: Mapped[int] = mapped_column(Integer, default=0)
    open_issues_count: Mapped[int] = mapped_column(Integer, default=0)
    watchers_count: Mapped[int] = mapped_column(Integer, default=0)

    primary_language: Mapped[str | None] = mapped_column(String(80), nullable=True)
    languages_json: Mapped[dict[str, int]] = mapped_column(JSON, default=dict)

    health_score: Mapped[float] = mapped_column(Float, default=0.0)
    health_breakdown_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    oss_metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    activity_status: Mapped[str] = mapped_column(String(30), default="active")
    bus_factor: Mapped[int] = mapped_column(Integer, default=1)
    ai_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_summary_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    latest_release_tag: Mapped[str | None] = mapped_column(String(100), nullable=True)
    latest_release_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    sync_window_days: Mapped[int] = mapped_column(Integer, default=365)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    sync_jobs: Mapped[list["SyncJob"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    repo_contributors: Mapped[list["RepoContributor"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    pull_requests: Mapped[list["PullRequest"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    issues: Mapped[list["Issue"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )
    weekly_rollups: Mapped[list["WeeklyActivityRollup"]] = relationship(
        back_populates="repository", cascade="all, delete-orphan"
    )


class SyncJob(Base):
    """Async repository analysis job tracking stage and progress."""

    __tablename__ = "sync_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int | None] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True
    )
    repo_full_name: Mapped[str] = mapped_column(String(260), index=True)
    requested_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(30), default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(100), default="Queued")
    progress_pct: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    repository: Mapped[Repository | None] = relationship(back_populates="sync_jobs")


class Contributor(Base):
    """Unique GitHub contributor identity."""

    __tablename__ = "contributors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    github_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    login: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    avatar_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    is_bot: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class RepoContributor(Base):
    """Per-repository activity summary for a contributor."""

    __tablename__ = "repo_contributors"
    __table_args__ = (
        UniqueConstraint("repository_id", "contributor_id", name="uq_repo_contributor"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    contributor_id: Mapped[int] = mapped_column(
        ForeignKey("contributors.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(30), default="external")
    role_method: Mapped[str] = mapped_column(String(40), default="external_pr")
    role_confidence: Mapped[str] = mapped_column(String(20), default="medium")
    commits_count: Mapped[int] = mapped_column(Integer, default=0)
    prs_opened: Mapped[int] = mapped_column(Integer, default=0)
    prs_merged: Mapped[int] = mapped_column(Integer, default=0)
    reviews_given: Mapped[int] = mapped_column(Integer, default=0)
    last_active_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    repository: Mapped[Repository] = relationship(back_populates="repo_contributors")
    contributor: Mapped[Contributor] = relationship()


class PullRequest(Base):
    """Normalized Pull Request record within the sync window."""

    __tablename__ = "pull_requests"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_number", name="uq_repo_pr_number"),
        Index("ix_pr_repo_created", "repository_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    github_number: Mapped[int] = mapped_column(Integer)
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("contributors.id", ondelete="SET NULL"), nullable=True, index=True
    )
    author_association: Mapped[str] = mapped_column(String(40), default="NONE")
    is_external: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    state: Mapped[str] = mapped_column(String(20), index=True)
    title: Mapped[str] = mapped_column(String(500))
    html_url: Mapped[str] = mapped_column(String(500))
    additions: Mapped[int] = mapped_column(Integer, default=0)
    deletions: Mapped[int] = mapped_column(Integer, default=0)
    changed_files: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    first_response_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    first_maintainer_response_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    repository: Mapped[Repository] = relationship(back_populates="pull_requests")
    author: Mapped[Contributor | None] = relationship()
    reviews: Mapped[list["PRReview"]] = relationship(
        back_populates="pull_request", cascade="all, delete-orphan"
    )


class PRReview(Base):
    """Individual review submitted on a pull request."""

    __tablename__ = "pr_reviews"
    __table_args__ = (
        Index("ix_review_pr_reviewer", "pull_request_id", "reviewer_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pull_request_id: Mapped[int] = mapped_column(
        ForeignKey("pull_requests.id", ondelete="CASCADE"), index=True
    )
    reviewer_id: Mapped[int | None] = mapped_column(
        ForeignKey("contributors.id", ondelete="SET NULL"), nullable=True, index=True
    )
    state: Mapped[str] = mapped_column(String(30))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    pull_request: Mapped[PullRequest] = relationship(back_populates="reviews")
    reviewer: Mapped[Contributor | None] = relationship()


class Issue(Base):
    """Normalized Issue record for triage velocity & Quest Board surfacing."""

    __tablename__ = "issues"
    __table_args__ = (
        UniqueConstraint("repository_id", "github_number", name="uq_repo_issue_number"),
        Index("ix_issue_repo_state", "repository_id", "state"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    github_number: Mapped[int] = mapped_column(Integer)
    author_id: Mapped[int | None] = mapped_column(
        ForeignKey("contributors.id", ondelete="SET NULL"), nullable=True
    )
    state: Mapped[str] = mapped_column(String(20), index=True)
    title: Mapped[str] = mapped_column(String(500))
    html_url: Mapped[str] = mapped_column(String(500))
    labels_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    comments_count: Mapped[int] = mapped_column(Integer, default=0)
    assignees_count: Mapped[int] = mapped_column(Integer, default=0)
    has_linked_pr: Mapped[bool] = mapped_column(Boolean, default=False)
    maintainer_responded: Mapped[bool] = mapped_column(Boolean, default=False)
    is_starter_friendly: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    first_response_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    first_maintainer_response_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    repository: Mapped[Repository] = relationship(back_populates="issues")
    author: Mapped[Contributor | None] = relationship()


class WeeklyActivityRollup(Base):
    """Pre-aggregated weekly time-series metrics for fast dashboard rendering."""

    __tablename__ = "weekly_activity_rollups"
    __table_args__ = (
        UniqueConstraint("repository_id", "week_start", name="uq_repo_week"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    repository_id: Mapped[int] = mapped_column(
        ForeignKey("repositories.id", ondelete="CASCADE"), index=True
    )
    week_start: Mapped[date] = mapped_column(Date, index=True)
    commits_count: Mapped[int] = mapped_column(Integer, default=0)
    prs_opened: Mapped[int] = mapped_column(Integer, default=0)
    prs_merged: Mapped[int] = mapped_column(Integer, default=0)
    external_prs_opened: Mapped[int] = mapped_column(Integer, default=0)
    external_prs_merged: Mapped[int] = mapped_column(Integer, default=0)
    issues_opened: Mapped[int] = mapped_column(Integer, default=0)
    issues_closed: Mapped[int] = mapped_column(Integer, default=0)
    active_contributors: Mapped[int] = mapped_column(Integer, default=0)
    is_anomaly: Mapped[bool] = mapped_column(Boolean, default=False)
    anomaly_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)

    repository: Mapped[Repository] = relationship(back_populates="weekly_rollups")
