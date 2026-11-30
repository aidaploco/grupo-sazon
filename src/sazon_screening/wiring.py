"""The composition root: builds the agent exactly as it runs in production.

The console, the web app and the evals all come through here, so what the evals measure is what
ships. The choices below come from docs/tool-loop-evaluation.md:

- the conversation runs as a tool loop on the agent model (gpt-6.2-sol at low effort, chosen in
  docs/model-comparison.md; Claude Sonnet 5.5 is one setting away), with the stable prompt placed
  where each vendor can cache it;
- a small model judges consent and reads every message in parallel, so an answer the agent
  model heard but did not save can still be caught by code;
- the stable prompt is cached, the loop stops once the reply is a fixed message, and nothing
  waits past the deadline.
"""

from dataclasses import dataclass

from sazon_screening.adapters.anthropic_llm import AnthropicLLM
from sazon_screening.adapters.clock import SystemClock
from sazon_screening.adapters.openai_llm import OpenAILoop, OpenAISmall
from sazon_screening.core.ports import Clock, LoopOptions, Metered, Store
from sazon_screening.core.turn import Deps
from sazon_screening.settings import Settings, missing_keys


@dataclass
class Agent:
    deps: Deps
    # (model, adapter) pairs, so a caller can read what the conversation cost.
    adapters: list[tuple[str, Metered]]


def _agent_loop(
    settings: Settings, provider: str, model: str, effort: str | None
) -> AnthropicLLM | OpenAILoop:
    # No hidden retries: the deadline is the only clock, and a timeout is counted, not retried.
    if provider == "openai":
        if settings.openai_api_key is None:
            raise RuntimeError("OPENAI_API_KEY is not set (see .env.example)")
        return OpenAILoop(settings.openai_api_key.get_secret_value(), model, effort=effort)
    if settings.anthropic_api_key is None:
        raise RuntimeError("ANTHROPIC_API_KEY is not set (see .env.example)")
    return AnthropicLLM(
        settings.anthropic_api_key.get_secret_value(),
        model,
        timeout=10.0,
        max_retries=0,
        effort=effort,
        cache=True,
    )


def build_small_model(
    settings: Settings,
    provider: str | None = None,
    model: str | None = None,
    effort: str | None = None,
) -> AnthropicLLM | OpenAISmall:
    """The small model as configured: it judges consent, reads every message as a safety net, and
    screens for injection and abuse. The arguments override the settings for one comparison arm."""
    provider = provider or settings.small_provider
    model = model or settings.small_model
    effort = effort or settings.small_effort
    if provider == "openai":
        if settings.openai_api_key is None:
            raise RuntimeError("OPENAI_API_KEY is not set (see .env.example)")
        return OpenAISmall(settings.openai_api_key.get_secret_value(), model, effort=effort)
    if settings.anthropic_api_key is None:
        raise RuntimeError("ANTHROPIC_API_KEY is not set (see .env.example)")
    return AnthropicLLM(settings.anthropic_api_key.get_secret_value(), model)


def build_agent(
    settings: Settings,
    store: Store,
    clock: Clock | None = None,
    *,
    agent_model: str | None = None,
    agent_provider: str | None = None,
    agent_effort: str | None = None,
    small_model: str | None = None,
    small_provider: str | None = None,
    small_effort: str | None = None,
    one_round: bool = True,
) -> Agent:
    """The agent as it ships. The keyword arguments override the settings for one arm of a
    comparison; everything else (the deadline, the guards) stays as configured."""
    provider = agent_provider or settings.agent_provider
    model = agent_model or settings.agent_model
    small_vendor = small_provider or settings.small_provider
    small_name = small_model or settings.small_model
    # One key per vendor in use, whichever seat it fills; a clear message beats an SDK traceback.
    overridden = settings.model_copy(
        update={"agent_provider": provider, "small_provider": small_vendor}
    )
    if missing := missing_keys(overridden):
        raise RuntimeError(f"{', '.join(missing)} is not set (see .env.example)")
    agent = _agent_loop(settings, provider, model, agent_effort or settings.agent_effort)
    small = build_small_model(settings, small_vendor, small_name, small_effort)
    deps = Deps(
        store=store,
        llm=small,
        clock=clock or SystemClock(),
        tool_llm=agent,
        guard=small,  # the same small model: one cheap verdict per message, beside the loop
        loop_options=LoopOptions(
            cache_friendly=True,
            deadline_s=settings.loop_deadline_s,
            rescue=True,
            early_stop=True,
            # A plain accepted answer takes one model call: the model saves it with a short
            # reaction and the code attaches the next question (docs/architecture.md, one-round
            # turns). Only the evaluation arms that compare against the old two-round turn turn
            # this off.
            one_round=one_round,
        ),
    )
    return Agent(deps, [(model, agent), (small_name, small)])
