"""The production wiring: what runs is what the evaluation measured."""

import pytest

from sazon_screening.adapters.anthropic_llm import AnthropicLLM
from sazon_screening.adapters.openai_llm import OpenAILoop, OpenAISmall
from sazon_screening.settings import Settings, missing_keys
from sazon_screening.wiring import build_agent, build_small_model


def _settings(**overrides) -> Settings:
    base = {
        "database_url": "postgresql://u:p@localhost:5434/db",
        "anthropic_api_key": "k",
        "openai_api_key": "o",
    }
    return Settings(_env_file=None, **{**base, **overrides})  # type: ignore[call-arg]


def _openai_only(**overrides) -> Settings:
    return _settings(anthropic_api_key=None, **overrides)


def test_the_agent_is_built_as_chosen():
    agent = build_agent(_openai_only(), store=object())  # type: ignore[arg-type]
    deps = agent.deps
    assert [m for m, _ in agent.adapters] == ["gpt-6.2-sol", "gpt-6-luna"]
    loop, small = agent.adapters[0][1], agent.adapters[1][1]
    assert isinstance(loop, OpenAILoop) and deps.tool_llm is loop  # the conversation runs on Sol
    assert loop._effort == "low"  # pyright: ignore[reportPrivateUsage]
    # The small model does three jobs, on the same vendor: the whole system needs one key.
    assert isinstance(small, OpenAISmall) and small._effort == "none"  # pyright: ignore[reportPrivateUsage]
    assert deps.llm is small and deps.guard is small
    options = deps.loop_options
    assert (options.cache_friendly, options.rescue, options.early_stop) == (True, True, True)
    assert options.deadline_s == 8.0


def test_the_defaults_need_only_the_openai_key():
    assert missing_keys(_openai_only()) == []
    assert missing_keys(_settings(openai_api_key=None, anthropic_api_key=None)) == [
        "OPENAI_API_KEY"
    ]


def test_claude_is_one_setting_away_for_either_seat():
    settings = _settings(
        agent_provider="anthropic",
        agent_model="claude-sonnet-5-5",
        small_provider="anthropic",
        small_model="claude-haiku-5-5",
        openai_api_key=None,
    )
    agent = build_agent(settings, store=object())  # type: ignore[arg-type]
    loop, small = agent.adapters[0][1], agent.adapters[1][1]
    assert isinstance(loop, AnthropicLLM) and loop._cache is True  # pyright: ignore[reportPrivateUsage]
    assert isinstance(small, AnthropicLLM) and agent.deps.guard is small
    assert [m for m, _ in agent.adapters] == ["claude-sonnet-5-5", "claude-haiku-5-5"]
    assert missing_keys(settings) == []  # and then only the Anthropic key is needed


def test_either_vendor_can_fill_either_seat():
    mixed = _settings(small_provider="anthropic", small_model="claude-haiku-5-5")
    agent = build_agent(mixed, store=object())  # type: ignore[arg-type]
    assert isinstance(agent.adapters[0][1], OpenAILoop)
    assert isinstance(agent.adapters[1][1], AnthropicLLM)
    assert missing_keys(_settings(small_provider="anthropic", anthropic_api_key=None)) == [
        "ANTHROPIC_API_KEY"
    ]


def test_the_models_and_deadline_come_from_settings():
    settings = _openai_only(agent_model="gpt-6-luna", loop_deadline_s=12.0, agent_effort="none")
    agent = build_agent(settings, store=object())  # type: ignore[arg-type]
    assert agent.adapters[0][0] == "gpt-6-luna"
    assert agent.deps.loop_options.deadline_s == 12.0
    loop = agent.adapters[0][1]
    assert isinstance(loop, OpenAILoop) and loop._effort == "none"  # pyright: ignore[reportPrivateUsage]


def test_a_comparison_run_can_override_the_agent_and_the_small_model_separately():
    agent = build_agent(
        _settings(),
        store=object(),  # type: ignore[arg-type]
        agent_provider="anthropic",
        agent_model="claude-haiku-5-5",
        agent_effort="low",
        small_provider="anthropic",
        small_model="claude-haiku-5-5",
    )
    assert isinstance(agent.adapters[0][1], AnthropicLLM)
    assert isinstance(agent.adapters[1][1], AnthropicLLM)


def test_the_small_model_can_be_built_on_its_own_for_the_guard_probe_and_the_smoke():
    assert isinstance(build_small_model(_openai_only()), OpenAISmall)
    assert isinstance(build_small_model(_settings(), "anthropic", "claude-haiku-5-5"), AnthropicLLM)


def test_a_missing_key_stops_startup_with_a_clear_message_naming_it():
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        build_agent(_settings(openai_api_key=None), store=object())  # type: ignore[arg-type]
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        build_agent(
            _settings(anthropic_api_key=None, small_provider="anthropic"),
            store=object(),  # type: ignore[arg-type]
        )
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        build_small_model(_settings(openai_api_key=None))
