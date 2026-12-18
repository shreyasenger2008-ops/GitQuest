"""Async SQLAlchemy engine and session management."""

import logging
from collections.abc import AsyncGenerator
from pathlib import Path

from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from sqlalchemy import event, inspect, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    """Base declarative class for all ORM models."""


settings = get_settings()

_engine_kwargs: dict = {"echo": False, "future": True}
if settings.database_url.startswith("sqlite"):
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    _engine_kwargs["pool_pre_ping"] = True
    _engine_kwargs["pool_size"] = 10
    _engine_kwargs["max_overflow"] = 20

engine = create_async_engine(settings.database_url, **_engine_kwargs)
if settings.database_url.startswith("sqlite"):

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async database session."""
    async with AsyncSessionLocal() as session:
        yield session


def _get_alembic_head_revision() -> str | None:
    """Return the head revision ID declared by local Alembic migration scripts."""
    alembic_ini = Path(__file__).resolve().parents[2] / "alembic.ini"
    if not alembic_ini.exists():
        return None
    cfg = AlembicConfig(str(alembic_ini))
    cfg.set_main_option("script_location", str(alembic_ini.parent / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def _get_current_db_revision(conn: Connection) -> str | None:
    """Read current Alembic revision from database, or None if uninitialized."""
    if not inspect(conn).has_table("alembic_version"):
        return None
    return conn.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar_one_or_none()


async def init_db() -> None:
    """Verify migration state and bootstrap local SQLite schema when running without migrations.

    Non-SQLite databases (e.g., PostgreSQL) are owned exclusively by Alembic migrations,
    so `Base.metadata.create_all` is never invoked for them.
    """
    from app.db import models  # noqa: F401

    current_settings = get_settings()
    head_rev = _get_alembic_head_revision()

    if not current_settings.database_url.startswith("sqlite"):
        async with engine.connect() as conn:
            current_rev = await conn.run_sync(_get_current_db_revision)
        if head_rev and current_rev != head_rev:
            logger.warning(
                "Database schema revision (%s) does not match Alembic head (%s). "
                "Run 'alembic upgrade head' before serving traffic.",
                current_rev or "unmigrated",
                head_rev,
            )
        return

    # Local SQLite dev convenience: create tables when uninitialized, and warn if an
    # Alembic-tracked SQLite file is behind the latest migration.
    async with engine.begin() as conn:
        current_rev = await conn.run_sync(_get_current_db_revision)
        if current_rev is not None and head_rev and current_rev != head_rev:
            logger.warning(
                "Local SQLite database revision (%s) is behind Alembic head (%s). "
                "Run 'alembic upgrade head' to apply pending migrations.",
                current_rev,
                head_rev,
            )
        await conn.run_sync(Base.metadata.create_all)
