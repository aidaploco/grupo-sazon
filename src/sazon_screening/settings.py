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
    openai_api_key: SecretStr | None = None  # needed while AGENT_PROVIDER=openai (the default)
    # Which vendor runs the conversation. Measured on four models (docs/model-comparison.md):
    # gpt-6.2-sol tied Claude Sonnet 5.5 on accuracy, had the steadier tail latency (p95 30% lower,
    # no deadline hits) and, with prompt caching, cost about a quarter as much. Sonnet stays one
    # setting away (AGENT_PROVIDER=anthropic, AGENT_MODEL=claude-sonnet-5-5). The small model
    # below is Anthropic's either way.
    agent_provider: Literal["anthropic", "openai"] = "openai"
    # Pinned on purpose: a model id that moves under us changes behaviour silently. The ids were
    # verified against each vendor's model list (Claude 2026-11-24, OpenAI 2026-11-25).
    agent_model: str = "gpt-6.2-sol"  # runs the conversation (the tool loop)
    # The small model: consent judge, the safety-net read of each message, the input guard.
    small_provider: Literal["anthropic", "openai"] = "anthropic"
    small_model: str = "claude-haiku-5-5"
    small_effort: str | None = None  # a reasoning effort, for a model that takes one
    # Low effort was the fastest and cheapest setting with no loss of accuracy on the
    # conversations we measured (docs/tool-loop-evaluation.md).
    # gpt-6.2-sol takes no "none", so "low" is also as light as it runs.
    agent_effort: str = "low"
    loop_deadline_s: float = 8.0  # longest a candidate waits before the fixed line goes out
    log_level: str = "INFO"


def missing_keys(settings: Settings) -> list[str]:
    """The API keys this configuration needs and does not have: one for each vendor in use."""
    needed: dict[str, SecretStr | None] = {}
    if "anthropic" in (settings.agent_provider, settings.small_provider):
        needed["ANTHROPIC_API_KEY"] = settings.anthropic_api_key
    if "openai" in (settings.agent_provider, settings.small_provider):
        needed["OPENAI_API_KEY"] = settings.openai_api_key
    return [
        name for name, key in needed.items() if key is None or not key.get_secret_value().strip()
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # database_url comes from the environment
