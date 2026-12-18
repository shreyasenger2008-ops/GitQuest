"""Application configuration and environment settings."""

import secrets
from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "GitQuest API"
    environment: str = "development"
    debug: bool | None = None

    # Defaults to local SQLite for frictionless local runs; use PostgreSQL in Docker/prod.
    database_url: str = "sqlite+aiosqlite:///./gitquest.db"
    redis_url: str = "redis://localhost:6379/0"
    use_arq_worker: bool = False

    # Ephemeral random secret in local dev if unset; must be explicitly provided in production.
    app_secret_key: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    token_encryption_key: str = ""

    github_client_id: str = ""
    github_client_secret: str = ""
    github_redirect_uri: str = "http://localhost:8000/api/auth/github/callback"
    github_fallback_token: str = ""
    github_webhook_secret: str = ""

    gemini_api_key: str = ""
    openai_api_key: str = ""

    frontend_url: str = "http://localhost:5173"
    cors_extra_origins: str = ""
    repo_cache_ttl_hours: int = 12
    sync_window_days: int = 365
    max_prs_per_sync: int = 300
    max_issues_per_sync: int = 250
    analyze_rate_limit_per_min: int = 5
    analyze_rate_limit_per_hour: int = 30
    analyze_force_rate_limit_per_min: int = 2
    analyze_force_rate_limit_per_hour: int = 10
    max_concurrent_sync_jobs: int = 10
    trust_proxy_headers: bool = False

    def get_cors_origins(self) -> list[str]:
        """Return deduplicated CORS allowed origins from config and dev defaults."""
        candidates: list[str] = []
        if self.frontend_url.strip():
            candidates.append(self.frontend_url.strip().rstrip("/"))
        for raw in self.cors_extra_origins.split(","):
            origin = raw.strip().rstrip("/")
            if origin:
                candidates.append(origin)
        if self.environment.lower() != "production":
            candidates.extend(["http://localhost:5173", "http://127.0.0.1:5173"])
        return list(dict.fromkeys(candidates))

    @model_validator(mode="after")
    def _validate_security_defaults(self) -> "Settings":
        is_prod = self.environment.lower() == "production"
        if self.debug is None:
            self.debug = not is_prod
        if is_prod and (
            "app_secret_key" not in self.model_fields_set
            or len(self.app_secret_key) < 32
            or "change-me" in self.app_secret_key.lower()
        ):
            raise ValueError(
                "APP_SECRET_KEY must be set to a strong >=32 char random secret in production."
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
