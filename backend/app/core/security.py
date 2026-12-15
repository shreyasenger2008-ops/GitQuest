"""Security utilities: JWT session tokens and Fernet OAuth token encryption."""

import base64
import hashlib
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _get_fernet() -> Fernet:
    settings = get_settings()
    if settings.token_encryption_key:
        raw_key = settings.token_encryption_key.encode("utf-8")
        try:
            return Fernet(raw_key)
        except ValueError:
            digest = hashlib.sha256(raw_key).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    digest = hashlib.sha256(settings.app_secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_token(plain_token: str) -> str:
    """Encrypt a GitHub OAuth access token for storage at rest."""
    return _get_fernet().encrypt(plain_token.encode("utf-8")).decode("utf-8")


def decrypt_token(cipher_token: str) -> str | None:
    """Decrypt a stored GitHub OAuth token, returning None if invalid."""
    try:
        return _get_fernet().decrypt(cipher_token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


def create_session_jwt(user_id: int, github_login: str, expires_hours: int = 72) -> str:
    """Create a signed JWT session token for an authenticated user."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "login": github_login,
        "iat": now,
        "exp": now + timedelta(hours=expires_hours),
    }
    return jwt.encode(payload, settings.app_secret_key, algorithm="HS256")


def decode_session_jwt(token: str) -> dict | None:
    """Validate and decode a session JWT; returns None on error or expiry."""
    settings = get_settings()
    try:
        return jwt.decode(token, settings.app_secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
