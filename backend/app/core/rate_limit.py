"""Lightweight per-IP sliding-window rate limiter with Redis and in-memory backends."""

import logging
import time
import uuid
from collections import defaultdict, deque

import redis.asyncio as aioredis
from fastapi import HTTPException, Request

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Fallback in-memory buckets: key -> timestamps (unix epoch seconds)
_memory_windows: dict[str, deque[float]] = defaultdict(deque)


def reset_rate_limiter() -> None:
    """Clear in-memory rate-limit buckets (used for isolated test runs)."""
    _memory_windows.clear()


def extract_client_ip(request: Request) -> str:
    """Extract caller IP from X-Forwarded-For only when proxy headers are trusted."""
    if get_settings().trust_proxy_headers:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            first_ip = forwarded_for.split(",", 1)[0].strip()
            if first_ip:
                return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


async def _check_redis_window(
    redis_url: str,
    key: str,
    limit: int,
    window_seconds: int,
    now: float,
) -> tuple[bool, int]:
    """Check and record request against a Redis sorted-set sliding window."""
    client = aioredis.from_url(
        redis_url,
        decode_responses=True,
        socket_connect_timeout=1.0,
        socket_timeout=1.0,
    )
    cutoff = now - window_seconds
    member = f"{now}:{uuid.uuid4().hex}"
    try:
        pipe = client.pipeline(transaction=True)
        pipe.zremrangebyscore(key, 0, cutoff)
        pipe.zcard(key)
        pipe.zrange(key, 0, 0, withscores=True)
        _, count, oldest = await pipe.execute()

        if int(count) >= limit:
            oldest_ts = float(oldest[0][1]) if oldest else now
            retry_after = max(1, int(window_seconds - (now - oldest_ts)) + 1)
            return False, retry_after

        write_pipe = client.pipeline(transaction=True)
        write_pipe.zadd(key, {member: now})
        write_pipe.expire(key, window_seconds + 5)
        await write_pipe.execute()
        return True, 0
    finally:
        await client.aclose()


def _check_memory_window(
    key: str,
    limit: int,
    window_seconds: int,
    now: float,
) -> tuple[bool, int]:
    """Check and record request against an in-memory sliding window."""
    bucket = _memory_windows[key]
    cutoff = now - window_seconds
    while bucket and bucket[0] <= cutoff:
        bucket.popleft()

    if len(bucket) >= limit:
        oldest_ts = bucket[0]
        retry_after = max(1, int(window_seconds - (now - oldest_ts)) + 1)
        return False, retry_after

    bucket.append(now)
    return True, 0


async def enforce_analyze_rate_limit(request: Request, *, force: bool) -> None:
    """Enforce per-IP minute and hour sliding-window limits on repo analysis requests."""
    settings = get_settings()
    ip = extract_client_ip(request)
    now = time.time()

    if force:
        tier = "force"
        windows = (
            ("min", settings.analyze_force_rate_limit_per_min, 60),
            ("hour", settings.analyze_force_rate_limit_per_hour, 3600),
        )
    else:
        tier = "standard"
        windows = (
            ("min", settings.analyze_rate_limit_per_min, 60),
            ("hour", settings.analyze_rate_limit_per_hour, 3600),
        )

    use_redis = bool(
        settings.redis_url
        and (settings.use_arq_worker or "redis_url" in settings.model_fields_set)
    )
    for label, limit, window_seconds in windows:
        if limit <= 0:
            continue
        key = f"gitquest:ratelimit:analyze:{tier}:{label}:{ip}"
        allowed = True
        retry_after = 1

        if use_redis:
            try:
                allowed, retry_after = await _check_redis_window(
                    settings.redis_url, key, limit, window_seconds, now
                )
            except Exception:
                logger.warning(
                    "Redis rate limiter unavailable; falling back to in-memory limiter.",
                    exc_info=True,
                )
                allowed, retry_after = _check_memory_window(key, limit, window_seconds, now)
        else:
            allowed, retry_after = _check_memory_window(key, limit, window_seconds, now)

        if not allowed:
            raise HTTPException(
                status_code=429,
                detail=(
                    f"Rate limit exceeded for repository analysis ({limit} requests per {label}). "
                    f"Try again in {retry_after}s."
                ),
                headers={"Retry-After": str(retry_after)},
            )
