"""Configuration from the environment. Missing required values stop startup."""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # hide_input_in_errors: a failed validation must never echo the values it read, and
    # the environment holds an API key.
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None  # only for AGENT_PROVIDER=openai (the model comparison)
    # Which vendor runs the conversation. Anthropic is the default; OpenAI exists so the choice was
    # measured, not assumed (docs/model-comparison.md). The small model is always Anthropic.
    agent_provider: Literal["anthropic", "openai"] = "anthropic"
    # Pinned on purpose: a model id that moves under us changes behaviour silently. Both ids
    # were verified against the Claude API model list on 2026-11-24.
    agent_model: str = "claude-sonnet-5-5"  # runs the conversation (the tool loop)
    small_model: str = "claude-haiku-5-5"  # consent judge and the safety-net read of each message
    # Low effort was the fastest and cheapest setting with no loss of accuracy on the
    # conversations we measured (docs/tool-loop-evaluation.md).
    agent_effort: str = "low"
    loop_deadline_s: float = 8.0  # longest a candidate waits before the fixed line goes out
    log_level: str = "INFO"


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # database_url comes from the environment
