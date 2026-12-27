from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_SECRET_MARKERS = (
    "replace_with",
    "change_me",
    "changeme",
    "your_secret",
    "secret_key",
    "dev_secret",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "ResolveHQ"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    debug: bool = False
    enable_docs: bool = True
    cors_origins: str = ""

    database_url: str
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=10, ge=0, le=100)
    db_pool_timeout: int = Field(default=30, ge=1, le=120)

    # No default fallback: JWT_SECRET_KEY must always be provided via environment.
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=30, ge=1, le=1440)

    # Redis caching (optional dependency by default for resilient local/prod operation).
    redis_url: str = "redis://redis:6379/0"
    redis_required: bool = False
    workload_cache_ttl_seconds: int = Field(default=60, ge=1, le=3600)

    # Structured logging
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["json", "text"] = "json"

    # Auth rate limiting
    rate_limit_enabled: bool = True
    rate_limit_register_max: int = Field(default=10, ge=1, le=1000)
    rate_limit_login_max: int = Field(default=20, ge=1, le=1000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    trust_proxy_headers: bool = False

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        # Cloud platforms (e.g., Render) supply postgres:// or postgresql:// URLs;
        # normalize them to the psycopg v3 SQLAlchemy driver dialect.
        if value.startswith("postgres://"):
            return "postgresql+psycopg://" + value.removeprefix("postgres://")
        if value.startswith("postgresql://"):
            return "postgresql+psycopg://" + value.removeprefix("postgresql://")
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def validate_production_security(self) -> "Settings":
        if self.app_env == "production":
            if self.debug:
                raise ValueError("DEBUG must be false in production.")
            if "*" in self.cors_origin_list:
                raise ValueError("CORS_ORIGINS must not contain '*' in production.")
            secret_lower = self.jwt_secret_key.strip().lower()
            if len(self.jwt_secret_key.strip()) < 32:
                raise ValueError(
                    "JWT_SECRET_KEY must be at least 32 characters in production."
                )
            if any(marker in secret_lower for marker in _INSECURE_SECRET_MARKERS):
                raise ValueError(
                    "JWT_SECRET_KEY contains an insecure placeholder value."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
