"""The production wiring: what runs is what the evaluation measured."""

import pytest

from sazon_screening.adapters.llm import AnthropicLLM
from sazon_screening.adapters.openai_llm import OpenAILoop, OpenAISmall
from sazon_screening.settings import Settings, missing_keys
from sazon_screening.wiring import build_agent


def _settings(**overrides) -> Settings:
    base = {
        "database_url": "postgresql://u:p@localhost:5434/db",
        "anthropic_api_key": "k",
        "openai_api_key": "o",
    }
    return Settings(_env_file=None, **{**base, **overrides})  # type: ignore[call-arg]


def test_the_agent_is_built_as_chosen():
    agent = build_agent(_settings(), store=object())  # type: ignore[arg-type]
    deps = agent.deps
    assert [m for m, _ in agent.adapters] == ["gpt-6.2-sol", "claude-haiku-5-5"]
    loop = agent.adapters[0][1]
    assert isinstance(loop, OpenAILoop) and deps.tool_llm is loop  # the conversation runs on Sol
    assert loop._effort == "low"  # pyright: ignore[reportPrivateUsage]
    # The small model is Anthropic's whatever runs the conversation, and does three jobs.
    small = agent.adapters[1][1]
    assert isinstance(small, AnthropicLLM)
    assert deps.llm is small and deps.guard is small
    options = deps.loop_options
    assert (options.cache_friendly, options.rescue, options.early_stop) == (True, True, True)
    assert options.deadline_s == 8.0


def test_claude_is_one_setting_away():
    settings = _settings(agent_provider="anthropic", agent_model="claude-sonnet-5-5")
    agent = build_agent(settings, store=object())  # type: ignore[arg-type]
    loop = agent.adapters[0][1]
    assert isinstance(loop, AnthropicLLM) and agent.deps.tool_llm is loop
    assert loop._effort == "low" and loop._cache is True  # pyright: ignore[reportPrivateUsage]
    assert [m for m, _ in agent.adapters] == ["claude-sonnet-5-5", "claude-haiku-5-5"]


def test_the_models_and_deadline_come_from_settings():
    settings = _settings(agent_model="gpt-6-luna", loop_deadline_s=12.0, agent_effort="none")
    agent = build_agent(settings, store=object())  # type: ignore[arg-type]
    assert agent.adapters[0][0] == "gpt-6-luna"
    assert agent.deps.loop_options.deadline_s == 12.0
    loop = agent.adapters[0][1]
    assert isinstance(loop, OpenAILoop) and loop._effort == "none"  # pyright: ignore[reportPrivateUsage]


def test_a_model_and_vendor_can_be_overridden_for_a_comparison_run():
    agent = build_agent(
        _settings(),
        store=object(),  # type: ignore[arg-type]
        agent_provider="anthropic",
        agent_model="claude-haiku-5-5",
        agent_effort="low",
    )
    assert agent.adapters[0][0] == "claude-haiku-5-5"
    assert isinstance(agent.adapters[0][1], AnthropicLLM)


def test_a_missing_anthropic_key_stops_startup_with_a_clear_message():
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        build_agent(_settings(anthropic_api_key=None), store=object())  # type: ignore[arg-type]


def test_a_missing_openai_key_stops_startup_with_the_default_vendor():
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        build_agent(_settings(openai_api_key=None), store=object())  # type: ignore[arg-type]


def test_the_openai_key_is_not_needed_when_claude_runs_the_conversation():
    settings = _settings(
        openai_api_key=None, agent_provider="anthropic", agent_model="claude-sonnet-5-5"
    )
    assert build_agent(settings, store=object()).adapters[0][0] == "claude-sonnet-5-5"  # type: ignore[arg-type]


def test_missing_keys_names_exactly_what_this_configuration_needs():
    assert missing_keys(_settings()) == []
    assert missing_keys(_settings(openai_api_key=None)) == ["OPENAI_API_KEY"]
    assert missing_keys(_settings(openai_api_key=None, anthropic_api_key=None)) == [
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
    ]
    assert missing_keys(_settings(openai_api_key="  ")) == ["OPENAI_API_KEY"]  # blank is missing
    claude = _settings(openai_api_key=None, agent_provider="anthropic")
    assert missing_keys(claude) == []
    assert missing_keys(_settings(anthropic_api_key=None, agent_provider="anthropic")) == [
        "ANTHROPIC_API_KEY"
    ]


def test_the_small_model_can_be_openais_and_then_does_all_three_jobs():
    settings = _settings(
        anthropic_api_key=None,
        small_provider="openai",
        small_model="gpt-6-luna",
        small_effort="none",
    )
    agent = build_agent(settings, store=object())  # type: ignore[arg-type]
    small = agent.adapters[1][1]
    assert isinstance(small, OpenAISmall) and agent.adapters[1][0] == "gpt-6-luna"
    assert agent.deps.llm is small and agent.deps.guard is small
    assert small._effort == "none"  # pyright: ignore[reportPrivateUsage]


def test_one_openai_key_is_enough_when_openai_fills_both_seats():
    both = _settings(anthropic_api_key=None, small_provider="openai", small_model="gpt-6-luna")
    assert missing_keys(both) == []
    assert missing_keys(_settings(anthropic_api_key=None)) == [
        "ANTHROPIC_API_KEY"
    ]  # Haiku needs it


def test_a_comparison_run_can_swap_only_the_small_model():
    agent = build_agent(
        _settings(),
        store=object(),  # type: ignore[arg-type]
        small_provider="openai",
        small_model="gpt-6-luna",
        small_effort="none",
    )
    assert [m for m, _ in agent.adapters] == ["gpt-6.2-sol", "gpt-6-luna"]
    assert isinstance(agent.adapters[0][1], OpenAILoop)  # the agent is untouched
