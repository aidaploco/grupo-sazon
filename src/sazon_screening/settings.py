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
    # One key per vendor in use. With the defaults only OpenAI is needed; the Anthropic key is for
    # running either model on Claude, and for the evaluation harness (the simulated applicant).
    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    # Which vendor runs the conversation. Measured on four models (docs/model-comparison.md):
    # gpt-6.2-sol tied Claude Sonnet 5.5 on accuracy, had the steadier tail latency (p95 30% lower,
    # no deadline hits) and, with prompt caching, cost about a quarter as much. Sonnet stays one
    # setting away (AGENT_PROVIDER=anthropic, AGENT_MODEL=claude-sonnet-5-5).
    agent_provider: Literal["anthropic", "openai"] = "openai"
    # Pinned on purpose: a model id that moves under us changes behaviour silently. The ids were
    # verified against each vendor's model list (Claude 2026-11-24, OpenAI 2026-11-25).
    agent_model: str = "gpt-6.2-sol"  # runs the conversation (the tool loop)
    # The small model: consent judge, the safety-net read of each message, the input guard.
    # gpt-6-luna with reasoning off matched Claude Haiku 5.5 on everything measured (identical guard
    # verdicts on 103 messages, 24 of 24 conversations right) at the same price, and puts the whole
    # system on one vendor (docs/model-comparison.md, follow-up 2). Haiku is one setting away
    # (SMALL_PROVIDER=anthropic, SMALL_MODEL=claude-haiku-5-5, SMALL_EFFORT unset).
    small_provider: Literal["anthropic", "openai"] = "openai"
    small_model: str = "gpt-6-luna"
    small_effort: str | None = "none"  # a reasoning effort, for a model that takes one
    # Low effort was the fastest and cheapest setting with no loss of accuracy on the
    # conversations we measured (docs/tool-loop-evaluation.md).
    # gpt-6.2-sol takes no "none", so "low" is also as light as it runs.
    agent_effort: str = "low"
    # Voice (docs/voice.md). Off unless the LiveKit and Deepgram keys are set. One agent name per
    # stack: a native dev worker and the Docker one under the same name would split calls.
    livekit_url: str | None = None
    livekit_api_key: SecretStr | None = None
    livekit_api_secret: SecretStr | None = None
    deepgram_api_key: SecretStr | None = None
    voice_agent_name: str = "sazon-voice"
    voice_token_ttl_s: int = 900  # the browser must join within this long of asking
    # Limits on a call: every minute spends speech and model credit.
    voice_max_call_s: int = 600  # one call lasts at most this long; the chat carries on in writing
    voice_silence_s: float = 20  # this much quiet gets "are you still there?", twice gets a goodbye
    voice_daily_cap: int = 50  # calls started per day across the site
    # A caller who asks for the other language, or plainly speaks it, is handed to that language's
    # voice (docs/voice.md). Off: in real calls it made the agent slower and harder to talk to, and
    # it does not hear a switch asked for in the wrong language. A call keeps the language chosen
    # on the page.
    voice_language_switch: bool = False
    # Diagnostics for trying recognition modes. Never on in a real deployment: the first sets the
    # recognition language of every step (for example "multi"), the second logs what was heard.
    voice_stt_language: str | None = None
    voice_log_transcripts: bool = False
    loop_deadline_s: float = 8.0  # longest a candidate waits before the fixed line goes out
    # One model round for a plain answer: the model saves it and adds a short reaction, and the
    # code attaches the next question. Off until measured against the full suite.
    one_round: bool = False
    # Silence (Phase 1 §6): measured from the assistant's last question; nudges do not restart it.
    # Fractions are allowed, so a demo can use seconds (STALL_AFTER_MINUTES=0.1).
    stall_after_minutes: float = 10  # in_progress -> stalled
    nudge_after_hours: tuple[float, ...] = (4, 24)  # the wording exists for two nudges
    abandon_after_hours: float = 72  # stalled -> abandoned
    quiet_hours_start: int = 21  # no nudge from this local hour...
    quiet_hours_end: int = 8  # ...until this one
    worker_interval_s: float = 30  # how often the sweeper looks
    # Privacy (Phase 1 §6): everything about a candidate goes this long after their last activity.
    # ASSUMED: the brief gives no period. 180 days covers a hiring round and a re-application.
    retention_days: int = 180
    retention_every_s: float = 3600  # how often the worker looks for expired candidates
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
