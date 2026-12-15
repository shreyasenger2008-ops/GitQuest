"""Grounded AI onboarding brief generator with deterministic fallback."""

import logging
from typing import Any

import httpx

from app.analytics.scoring import build_grounded_brief
from app.core.config import get_settings

logger = logging.getLogger(__name__)


async def generate_repo_brief(
    full_name: str,
    primary_language: str | None,
    assessment: dict[str, Any],
    recent_pr_titles: list[str],
    starter_issue_titles: list[str],
) -> str:
    """Generate a concise OSS onboarding brief using Gemini/OpenAI or a grounded heuristic."""
    fallback = build_grounded_brief(
        full_name=full_name,
        primary_language=primary_language,
        assessment=assessment,
        recent_pr_titles=recent_pr_titles,
        starter_issue_titles=starter_issue_titles,
    )
    settings = get_settings()

    prompt = (
        f"You are writing a 3-sentence objective brief for an open-source contributor evaluating {full_name} ({primary_language}).\n"
        f"Verified metrics: Health Score {assessment['health_score']}/100, Status={assessment['activity_status']}, "
        f"Bus Factor={assessment['bus_factor']}, External PR merge rate={assessment['oss_metrics']['external_merge_rate_pct']}%, "
        f"Median external PR response={assessment['oss_metrics']['median_external_response_hours']}h, "
        f"Starter issues open={assessment['oss_metrics']['starter_issues_open']}.\n"
        f"Recent merged PRs: {recent_pr_titles[:5]}\n"
        f"Open starter issues: {starter_issue_titles[:3]}\n"
        "Summarize current momentum, maintainer responsiveness, and where a contributor can best help. Be factual and concise."
    )

    if settings.gemini_api_key:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent",
                    params={"key": settings.gemini_api_key},
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                )
                if resp.status_code == 200:
                    data = resp.json()
                    text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                    if text:
                        return text
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            logger.warning("Gemini brief generation failed; using deterministic fallback: %s", exc)

    if settings.openai_api_key:
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                    json={
                        "model": "gpt-4o-mini",
                        "messages": [{"role": "user", "content": prompt}],
                        "max_tokens": 200,
                    },
                )
                if resp.status_code == 200:
                    data = resp.json()
                    text = data["choices"][0]["message"]["content"].strip()
                    if text:
                        return text
        except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
            logger.warning("Gemini brief generation failed; using deterministic fallback: %s", exc)

    return fallback
