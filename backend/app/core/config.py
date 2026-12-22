import ipaddress
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MAX_FILE_SIZE_BYTES = 104_857_600
DEFAULT_QUOTA_BYTES = 1_073_741_824
DEFAULT_TRASH_RETENTION_DAYS = 30


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Cloud Drive API"
    environment: Literal["development", "test", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = (
        "postgresql+asyncpg://cloud_drive:cloud_drive_dev@localhost:5432/cloud_drive"
    )
    jwt_access_secret: SecretStr
    jwt_refresh_secret: SecretStr
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    cors_origins: list[str] = ["http://localhost:5173"]
    frontend_url: str = "http://localhost:5173"
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    google_redirect_uri: str | None = None
    cookie_domain: str | None = None
    cookie_secure: bool = False
    cookie_same_site: Literal["lax", "strict", "none"] = "lax"
    s3_endpoint_url: str = "http://localhost:9000"
    s3_region: str = "us-east-1"
    s3_access_key_id: str = "minioadmin"
    s3_secret_access_key: SecretStr = SecretStr("minioadmin")
    s3_addressing_style: Literal["auto", "virtual", "path"] = "path"
    max_file_size_bytes: int = MAX_FILE_SIZE_BYTES
    default_quota_bytes: int = DEFAULT_QUOTA_BYTES
    trash_retention_days: int = DEFAULT_TRASH_RETENTION_DAYS
    db_pool_size: int = 5
    db_max_overflow: int = 10
    rate_limit_enabled: bool = True
    rate_limit_register: str = "5/minute"
    rate_limit_login: str = "10/minute"
    rate_limit_refresh: str = "20/minute"
    rate_limit_public_password: str = "10/minute"
    rate_limit_storage_uri: SecretStr = SecretStr("memory://")
    rate_limit_trusted_proxies: list[str] = Field(default_factory=list)
    s3_bucket: str = Field(
        default="cloud-drive-dev",
        validation_alias=AliasChoices("S3_BUCKET_NAME", "S3_BUCKET"),
    )

    @field_validator("jwt_access_secret", "jwt_refresh_secret")
    @classmethod
    def validate_jwt_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < 32:
            raise ValueError("JWT secrets must be at least 32 characters long")
        return value

    @field_validator("database_url")
    @classmethod
    def require_async_database_driver(cls, value: str) -> str:
        if not value.startswith("postgresql+asyncpg://"):
            raise ValueError("DATABASE_URL must use the postgresql+asyncpg:// driver")
        return value

    @field_validator(
        "max_file_size_bytes",
        "default_quota_bytes",
        "trash_retention_days",
        "db_pool_size",
    )
    @classmethod
    def require_positive_limits(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("Configured limits must be greater than zero")
        return value

    @field_validator("db_max_overflow")
    @classmethod
    def require_nonnegative_overflow(cls, value: int) -> int:
        if value < 0:
            raise ValueError("DB_MAX_OVERFLOW cannot be negative")
        return value

    @field_validator("rate_limit_trusted_proxies")
    @classmethod
    def validate_trusted_proxies(cls, value: list[str]) -> list[str]:
        try:
            return [str(ipaddress.ip_network(proxy, strict=False)) for proxy in value]
        except ValueError as error:
            raise ValueError("RATE_LIMIT_TRUSTED_PROXIES must contain IPs or CIDRs") from error


@lru_cache
def get_settings() -> Settings:
    return Settings()
