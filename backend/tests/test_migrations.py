"""Alembic migration and database initialization tests."""

import logging
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from alembic.config import Config

from alembic import command
from app.core.config import get_settings
from app.db import session as db_session


def test_alembic_upgrade_head_on_fresh_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "fresh_migrated.db"
    db_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    get_settings.cache_clear()

    backend_dir = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))

    try:
        command.upgrade(cfg, "head")
        with sqlite3.connect(db_file) as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            repo_cols = {
                row[1] for row in conn.execute("PRAGMA table_info(repositories)").fetchall()
            }
            rev = conn.execute("SELECT version_num FROM alembic_version").fetchone()

        assert {
            "alembic_version",
            "users",
            "repositories",
            "contributors",
            "repo_contributors",
            "pull_requests",
            "pr_reviews",
            "issues",
            "weekly_activity_rollups",
            "sync_jobs",
        }.issubset(tables)
        assert "is_demo" in repo_cols
        assert "first_maintainer_response_at" in {
            row[1]
            for row in sqlite3.connect(db_file)
            .execute("PRAGMA table_info(pull_requests)")
            .fetchall()
        }
        assert rev is not None and rev[0] == "004_repo_is_demo"
    finally:
        get_settings.cache_clear()


async def test_init_db_skips_create_all_and_warns_for_unmigrated_non_sqlite(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    fake_conn = MagicMock()

    async def _run_sync(fn, *args, **kwargs):
        return None  # simulate unmigrated DB (no alembic_version table)

    fake_conn.run_sync = _run_sync

    class _ConnectCtx:
        async def __aenter__(self):
            return fake_conn

        async def __aexit__(self, exc_type, exc, tb):
            return None

    class _FakeEngine:
        def connect(self):
            return _ConnectCtx()

    create_all_called = False

    def _fail_if_called(*args, **kwargs):
        nonlocal create_all_called
        create_all_called = True

    monkeypatch.setattr(
        db_session,
        "get_settings",
        lambda: SimpleNamespace(database_url="postgresql+asyncpg://user:pw@localhost:5432/db"),
    )
    monkeypatch.setattr(db_session, "engine", _FakeEngine())
    monkeypatch.setattr(db_session.Base.metadata, "create_all", _fail_if_called)

    with caplog.at_level(logging.WARNING):
        await db_session.init_db()

    assert create_all_called is False
    assert "does not match Alembic head" in caplog.text
