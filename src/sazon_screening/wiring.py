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

from sazon_screening.adapters.clock import SystemClock
from sazon_screening.adapters.llm import AnthropicLLM
from sazon_screening.adapters.openai_llm import OpenAILoop
from sazon_screening.core.ports import Clock, LoopOptions, Metered, Store
from sazon_screening.core.turn import Deps
from sazon_screening.settings import Settings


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


def build_agent(
    settings: Settings,
    store: Store,
    clock: Clock | None = None,
    *,
    agent_model: str | None = None,
    agent_provider: str | None = None,
    agent_effort: str | None = None,
) -> Agent:
    """The agent as it ships. The keyword arguments override the settings for one arm of a
    comparison; everything else (the small model, the deadline, the guards) stays as configured."""
    if settings.anthropic_api_key is None:  # the small model is Anthropic's in every arm
        raise RuntimeError("ANTHROPIC_API_KEY is not set (see .env.example)")
    provider = agent_provider or settings.agent_provider
    model = agent_model or settings.agent_model
    agent = _agent_loop(settings, provider, model, agent_effort or settings.agent_effort)
    small = AnthropicLLM(settings.anthropic_api_key.get_secret_value(), settings.small_model)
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
        ),
    )
    return Agent(deps, [(model, agent), (settings.small_model, small)])
