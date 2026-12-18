"""GitHub OAuth authentication endpoints."""

from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_optional_user
from app.core.config import get_settings
from app.core.security import (
    SESSION_COOKIE_NAME,
    SESSION_JWT_EXPIRE_HOURS,
    create_oauth_state,
    create_session_jwt,
    encrypt_token,
    verify_oauth_state,
)
from app.db.models import User
from app.db.session import get_db

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/github/status")
async def oauth_config_status() -> dict:
    """Expose whether GitHub OAuth credentials are configured on this server."""
    settings = get_settings()
    return {
        "oauth_configured": bool(settings.github_client_id and settings.github_client_secret),
    }


@router.get("/github/login")
async def github_login() -> RedirectResponse:
    """Redirect browser to GitHub OAuth authorization screen."""
    settings = get_settings()
    if not settings.github_client_id or not settings.github_client_secret:
        raise HTTPException(
            status_code=501,
            detail="GitHub OAuth is not configured. Set GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET in .env.",
        )
    params = urlencode(
        {
            "client_id": settings.github_client_id,
            "redirect_uri": settings.github_redirect_uri,
            "scope": "read:user",
            "state": create_oauth_state(),
        }
    )
    return RedirectResponse(f"https://github.com/login/oauth/authorize?{params}")


@router.get("/github/callback")
async def github_callback(
    code: str,
    state: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Exchange GitHub OAuth code for token, upsert user, and redirect with session JWT."""
    settings = get_settings()
    if not settings.github_client_id or not settings.github_client_secret:
        raise HTTPException(status_code=501, detail="GitHub OAuth is not configured.")
    if not verify_oauth_state(state):
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state.")

    async with httpx.AsyncClient(timeout=15.0) as client:
        token_resp = await client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            data={
                "client_id": settings.github_client_id,
                "client_secret": settings.github_client_secret,
                "code": code,
                "redirect_uri": settings.github_redirect_uri,
            },
        )
        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        if not access_token:
            raise HTTPException(status_code=400, detail="Failed to exchange GitHub OAuth code.")

        user_resp = await client.get(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github+json",
            },
        )
        if user_resp.status_code != 200:
            raise HTTPException(status_code=400, detail="Failed to fetch GitHub user profile.")
        gh_user = user_resp.json()

    res = await db.execute(select(User).where(User.github_id == gh_user["id"]))
    user = res.scalar_one_or_none()
    encrypted = encrypt_token(access_token)
    if not user:
        user = User(
            github_id=gh_user["id"],
            login=gh_user["login"],
            name=gh_user.get("name"),
            avatar_url=gh_user.get("avatar_url"),
            access_token_encrypted=encrypted,
        )
        db.add(user)
    else:
        user.login = gh_user["login"]
        user.name = gh_user.get("name")
        user.avatar_url = gh_user.get("avatar_url")
        user.access_token_encrypted = encrypted
    await db.commit()
    await db.refresh(user)

    jwt_token = create_session_jwt(user.id, user.login)
    redirect_target = f"{settings.frontend_url.rstrip('/')}/auth/callback"
    response = RedirectResponse(redirect_target, status_code=302)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=jwt_token,
        max_age=SESSION_JWT_EXPIRE_HOURS * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.environment.lower() == "production",
        path="/",
    )
    return response


@router.post("/logout")
async def logout(response: Response) -> dict:
    """Clear the HttpOnly session cookie."""
    settings = get_settings()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=settings.environment.lower() == "production",
    )
    return {"ok": True}


@router.get("/me")
async def current_user(user: User | None = Depends(get_optional_user)) -> dict:
    """Return currently authenticated GitHub user or null."""
    if not user:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": True,
        "user": {
            "id": user.id,
            "login": user.login,
            "name": user.name,
            "avatar_url": user.avatar_url,
        },
    }
