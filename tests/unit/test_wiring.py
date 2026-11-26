"""The production wiring: what runs is what the evaluation measured."""

import pytest

from sazon_screening.adapters.llm import AnthropicLLM
from sazon_screening.adapters.openai_llm import OpenAILoop
from sazon_screening.settings import Settings
from sazon_screening.wiring import build_agent


def _settings(**overrides) -> Settings:
    base = {"database_url": "postgresql://u:p@localhost:5434/db", "anthropic_api_key": "k"}
    return Settings(_env_file=None, **{**base, **overrides})  # type: ignore[call-arg]


def test_the_agent_is_built_as_evaluated():
    agent = build_agent(_settings(), store=object())  # type: ignore[arg-type]
    deps = agent.deps
    assert [m for m, _ in agent.adapters] == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    assert deps.tool_llm is agent.adapters[0][1]  # the conversation runs on the agent model
    assert deps.llm is agent.adapters[1][1]  # consent and the safety net use the small one
    options = deps.loop_options
    assert (options.cache_friendly, options.rescue, options.early_stop) == (True, True, True)
    assert options.deadline_s == 8.0
    loop = agent.adapters[0][1]
    assert isinstance(loop, AnthropicLLM)
    assert loop._effort == "low" and loop._cache is True  # pyright: ignore[reportPrivateUsage]
    assert agent.deps.guard is agent.adapters[1][1]  # the input guard is the small model too


def test_the_models_and_deadline_come_from_settings():
    settings = _settings(
        agent_model="claude-haiku-5-5", loop_deadline_s=12.0, agent_effort="medium"
    )
    agent = build_agent(settings, store=object())  # type: ignore[arg-type]
    assert agent.adapters[0][0] == "claude-haiku-5-5"
    assert agent.deps.loop_options.deadline_s == 12.0
    loop = agent.adapters[0][1]
    assert isinstance(loop, AnthropicLLM) and loop._effort == "medium"  # pyright: ignore[reportPrivateUsage]


def test_a_model_can_be_overridden_for_a_comparison_run():
    agent = build_agent(_settings(), store=object(), agent_model="claude-haiku-5-5")  # type: ignore[arg-type]
    assert agent.adapters[0][0] == "claude-haiku-5-5"


def test_a_missing_api_key_stops_startup_with_a_clear_message():
    settings = Settings(_env_file=None, database_url="postgresql://u:p@localhost:5434/db")  # type: ignore[call-arg]
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        build_agent(settings, store=object())  # type: ignore[arg-type]


def test_the_other_vendor_runs_only_the_conversation():
    settings = _settings(openai_api_key="o")
    agent = build_agent(
        settings,
        store=object(),  # type: ignore[arg-type]
        agent_provider="openai",
        agent_model="gpt-6.2-sol",
        agent_effort="low",
    )
    loop = agent.deps.tool_llm
    assert isinstance(loop, OpenAILoop) and agent.adapters[0][0] == "gpt-6.2-sol"
    assert loop._effort == "low"  # pyright: ignore[reportPrivateUsage]
    # Held fixed in every arm: the small model, and what it does.
    assert isinstance(agent.deps.llm, AnthropicLLM) and agent.deps.guard is agent.deps.llm
    assert agent.deps.loop_options.rescue and agent.deps.loop_options.deadline_s == 8.0


def test_a_missing_openai_key_stops_startup_with_a_clear_message():
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        build_agent(_settings(), store=object(), agent_provider="openai", agent_model="gpt-6-luna")  # type: ignore[arg-type]
