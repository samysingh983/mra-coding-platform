from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration comes from environment variables (12-factor)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://mra:mra@localhost:5432/mra"
    test_database_url: str = "postgresql+psycopg://mra:mra@localhost:5432/mra_test"
    jwt_secret: str = "dev-only-secret-change-me"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 8 * 60  # one coder shift
    max_upload_mb: int = 50


@lru_cache
def get_settings() -> Settings:
    return Settings()
