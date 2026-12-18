"""ARQ worker entrypoint and dispatcher with local asyncio fallback."""

import asyncio
import logging
from typing import Any

from arq import create_pool
from arq.connections import RedisSettings

from app.core.config import get_settings
from app.worker.sync_service import run_repository_sync

logger = logging.getLogger(__name__)
_background_tasks: set[asyncio.Task[Any]] = set()


async def arq_sync_repository(ctx: dict[str, Any], job_id: int) -> None:
    """ARQ task wrapper executing a repository sync job."""
    await run_repository_sync(job_id)


class WorkerSettings:
    """Configuration class consumed by `arq app.worker.main.WorkerSettings`."""

    functions = [arq_sync_repository]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)


async def enqueue_sync_job(job_id: int, override_token: str | None = None) -> None:
    """Enqueue sync job to ARQ/Redis when enabled, else execute asynchronously in-process."""
    settings = get_settings()
    if settings.use_arq_worker and not override_token:
        try:
            pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
            await pool.enqueue_job("arq_sync_repository", job_id)
            await pool.close()
            return
        except Exception:
            logger.exception(
                "Failed to enqueue sync job %s to ARQ/Redis; falling back to in-process task.",
                job_id,
            )

    task = asyncio.create_task(run_repository_sync(job_id, override_token=override_token))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
