"""The vendor adapter, against a stub client: no network, no key."""

from types import SimpleNamespace

import pytest

from sazon_screening.adapters.llm import AnthropicLLM, LLMError
from sazon_screening.core.models import CandidateContext, Field, ProposedField, TurnUpdate

_USAGE = SimpleNamespace(input_tokens=10, output_tokens=5)


class StubClient:
    def __init__(self, response):
        self.calls: list[dict] = []
        self.messages = SimpleNamespace(parse=self._parse)
        self._response = response

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


def _context() -> CandidateContext:
    return CandidateContext(
        language="es", market="es", pending_field="licence", fields={}, history=[]
    )


def _llm(response) -> tuple[AnthropicLLM, StubClient]:
    client = StubClient(response)
    return AnthropicLLM("key", "claude-haiku-5-5", client=client), client  # type: ignore[arg-type]


def test_extract_returns_the_validated_update_and_sends_the_expected_request():
    update = TurnUpdate(language="es", proposed=[ProposedField(field=Field.LICENCE, raw="sí")])
    llm, client = _llm(SimpleNamespace(stop_reason="end_turn", parsed_output=update, usage=_USAGE))
    assert llm.extract(_context(), "sí tengo") == update
    call = client.calls[0]
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_format"] is TurnUpdate
    assert call["messages"] == [{"role": "user", "content": "sí tengo"}]
    assert "licence" in call["system"]  # the pending field reaches the prompt
    assert "temperature" not in call  # removed on current models: sending it is a 400


def test_a_refusal_raises_so_the_turn_falls_back():
    llm, _ = _llm(SimpleNamespace(stop_reason="refusal", parsed_output=None, usage=_USAGE))
    with pytest.raises(LLMError):
        llm.extract(_context(), "x")


def test_a_truncated_reply_raises():
    llm, _ = _llm(SimpleNamespace(stop_reason="max_tokens", parsed_output=None, usage=_USAGE))
    with pytest.raises(LLMError):
        llm.extract(_context(), "x")


def test_a_missing_parse_raises():
    llm, _ = _llm(SimpleNamespace(stop_reason="end_turn", parsed_output=None, usage=_USAGE))
    with pytest.raises(LLMError):
        llm.judge_yes_no("claro")


def test_judge_returns_the_answer():
    from sazon_screening.adapters.llm import _Verdict

    llm, client = _llm(
        SimpleNamespace(stop_reason="end_turn", parsed_output=_Verdict(answer="yes"), usage=_USAGE)
    )
    assert llm.judge_yes_no("claro que sí") == "yes"
    assert client.calls[0]["messages"][0]["content"] == "claro que sí"
