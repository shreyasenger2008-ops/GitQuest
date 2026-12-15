"""Application configuration and environment settings."""

from functools import lru_cache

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
    debug: bool = True

    # Defaults to local SQLite for frictionless local runs; use PostgreSQL in Docker/prod.
    database_url: str = "sqlite+aiosqlite:///./gitquest.db"
    redis_url: str = "redis://localhost:6379/0"
    use_arq_worker: bool = False

    app_secret_key: str = "gitquest-dev-secret-change-in-production-32chars"
    token_encryption_key: str = ""

    github_client_id: str = ""
    github_client_secret: str = ""
    github_redirect_uri: str = "http://localhost:8000/api/auth/github/callback"
    github_fallback_token: str = ""
    github_webhook_secret: str = ""

    gemini_api_key: str = ""
    openai_api_key: str = ""

    frontend_url: str = "http://localhost:5173"
    repo_cache_ttl_hours: int = 12
    sync_window_days: int = 365
    max_prs_per_sync: int = 300
    max_issues_per_sync: int = 250


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
