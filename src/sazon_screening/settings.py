"""Configuration from the environment. Missing required values stop startup."""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    anthropic_api_key: SecretStr | None = None
    # Pinned on purpose: a model id that moves under us changes behaviour silently.
    # Verified against the Claude API model list on 2026-11-24.
    llm_model: str = "claude-haiku-5-5"
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # database_url comes from the environment
