"""One contract, both vendors: the tool loop must behave the same whichever model is behind it.

The code around the loop (the gates, the deadline, the early stop) does not know which vendor it is
talking to, so an adapter that handled a deadline or a cut-off reply differently would break it
silently. Each vendor gets a stub client that speaks its own wire format; the assertions are the
same.
"""

import json
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx
import openai
import pytest

from sazon_screening.adapters.llm import AnthropicLLM, LLMError
from sazon_screening.adapters.openai_llm import OpenAILoop
from sazon_screening.core.models import HistoryItem
from sazon_screening.core.ports import LoopStats, ToolSpec

CHAT = [HistoryItem(role="agent", text="Hola"), HistoryItem(role="candidate", text="sí")]
TOOLS = [ToolSpec("save_answer", "Save.", {"type": "object", "properties": {}})]
REPLY = json.dumps({"reply": "¿Dónde vives?", "asks_field": "city", "language": "es"})
_REQUEST: Any = httpx.Request("POST", "http://stub")  # the openai SDK types its own httpx


class Stub:
    """Plays queued responses (or raises queued exceptions) and records every request."""

    def __init__(self, method: str, rounds: list[Any]) -> None:
        self.rounds, self.requests, self.options = list(rounds), [], []
        group = SimpleNamespace(**{method: self._call})
        self.messages = self.responses = group

    def with_options(self, **options: Any) -> "Stub":
        self.options.append(options)
        return self

    def _call(self, **request: Any) -> Any:
        self.requests.append(request)
        item = self.rounds.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


@dataclass
class Vendor:
    name: str
    method: str
    make: Any  # (client) -> adapter
    tool_round: Any  # (calls: list[(name, args)]) -> response
    final: Any  # (text) -> response
    cut_off: Any  # () -> response
    refusal: Any  # () -> response
    timeout: Exception


def _anthropic() -> Vendor:
    usage = SimpleNamespace(input_tokens=10, output_tokens=5)

    def tool_round(calls):
        blocks = [
            SimpleNamespace(type="tool_use", name=n, id=f"t{i}", input=a)
            for i, (n, a) in enumerate(calls)
        ]
        return SimpleNamespace(stop_reason="tool_use", content=blocks, usage=usage)

    def final(text):
        block = SimpleNamespace(type="text", text=text)
        return SimpleNamespace(stop_reason="end_turn", content=[block], usage=usage)

    return Vendor(
        "anthropic",
        "create",
        lambda client: AnthropicLLM("k", "m", client=client),
        tool_round,
        final,
        lambda: SimpleNamespace(stop_reason="max_tokens", content=[], usage=usage),
        lambda: SimpleNamespace(stop_reason="refusal", content=[], usage=usage),
        anthropic.APITimeoutError(request=_REQUEST),
    )


def _openai() -> Vendor:
    def usage(cached=4):
        details = SimpleNamespace(cached_tokens=cached, cache_write_tokens=0)
        return SimpleNamespace(input_tokens=10, output_tokens=5, input_tokens_details=details)

    def tool_round(calls):
        items = [
            SimpleNamespace(type="function_call", name=n, call_id=f"c{i}", arguments=json.dumps(a))
            for i, (n, a) in enumerate(calls)
        ]
        return SimpleNamespace(status="completed", output=items, output_text="", usage=usage())

    def final(text):
        part = SimpleNamespace(type="output_text", text=text)
        item = SimpleNamespace(type="message", content=[part])
        return SimpleNamespace(status="completed", output=[item], output_text=text, usage=usage())

    def refusal():
        part = SimpleNamespace(type="refusal", refusal="no")
        item = SimpleNamespace(type="message", content=[part])
        return SimpleNamespace(status="completed", output=[item], output_text="", usage=usage())

    return Vendor(
        "openai",
        "create",
        lambda client: OpenAILoop("k", "m", client=client),
        tool_round,
        final,
        lambda: SimpleNamespace(status="incomplete", output=[], output_text="", usage=usage()),
        refusal,
        openai.APITimeoutError(request=_REQUEST),
    )


@pytest.fixture(params=["anthropic", "openai"])
def vendor(request) -> Vendor:
    return {"anthropic": _anthropic, "openai": _openai}[request.param]()


def _loop(vendor: Vendor, rounds: list[Any]):
    client = Stub(vendor.method, rounds)
    return vendor.make(client), client


def run(adapter, **overrides):
    options: dict[str, Any] = {
        "system": "S",
        "messages": CHAT,
        "tools": TOOLS,
        "execute": lambda name, args: "accepted",
        "max_rounds": 4,
    }
    return adapter.run_tools(**{**options, **overrides})


def test_a_tool_round_runs_the_calls_and_records_them(vendor):
    seen = []
    adapter, client = _loop(
        vendor,
        [
            vendor.tool_round(
                [("save_answer", {"field": "licence"}), ("save_answer", {"field": "city"})]
            ),
            vendor.final(REPLY),
        ],
    )
    reply, stats = run(adapter, execute=lambda n, a: seen.append((n, a)) or f"ok {a['field']}")
    assert reply.reply == "¿Dónde vives?" and reply.asks_field == "city" and reply.language == "es"
    assert seen == [("save_answer", {"field": "licence"}), ("save_answer", {"field": "city"})]
    assert stats.tool_calls == [
        ("save_answer", {"field": "licence"}, "ok licence"),
        ("save_answer", {"field": "city"}, "ok city"),
    ]
    assert stats.model_calls == 2 and stats.input_tokens > 0 and stats.output_tokens > 0
    assert len(client.requests) == 2  # every call of a round is answered before the next request


def test_the_conversation_always_opens_with_the_applicant(vendor):
    adapter, client = _loop(vendor, [vendor.final(REPLY)])
    run(adapter, messages=[HistoryItem(role="agent", text="Hola")])
    sent = client.requests[0].get("messages") or client.requests[0]["input"]
    first = next(m for m in sent if m["role"] != "developer")  # a developer prompt may lead
    assert first["role"] == "user"


def test_the_loop_can_stop_as_soon_as_the_outcome_is_a_fixed_message(vendor):
    adapter, client = _loop(vendor, [vendor.tool_round([("save_answer", {})]), vendor.final(REPLY)])
    reply, stats = run(adapter, should_stop=lambda: True)
    assert reply.reply == "" and len(client.requests) == 1  # no second request
    assert stats.tool_calls and stats.model_calls == 1  # but what happened is kept


def test_a_spent_deadline_raises_before_calling_the_model(vendor):
    adapter, client = _loop(vendor, [vendor.final(REPLY)])
    with pytest.raises(LLMError, match="deadline"):
        run(adapter, deadline_s=0.1)
    assert client.requests == [] and adapter.usage["timeouts"] == 1


def test_each_request_gets_the_time_left_and_no_hidden_retries(vendor):
    adapter, client = _loop(vendor, [vendor.final(REPLY)])
    run(adapter, deadline_s=8.0)
    assert 0 < client.options[0]["timeout"] <= 8.0 and client.options[0]["max_retries"] == 0


def test_a_request_that_times_out_is_a_deadline_not_a_crash(vendor):
    adapter, _ = _loop(vendor, [vendor.timeout])
    with pytest.raises(LLMError, match="deadline"):
        run(adapter)
    assert adapter.usage["timeouts"] == 1


def test_a_model_that_never_stops_calling_tools_is_cut_off_and_its_calls_are_kept(vendor):
    adapter, _ = _loop(vendor, [vendor.tool_round([("save_answer", {})]) for _ in range(3)])
    stats = LoopStats()  # owned by the caller, so it survives the exception
    with pytest.raises(LLMError, match="allowed rounds"):
        run(adapter, max_rounds=3, stats=stats)
    assert len(stats.tool_calls) == 3 and stats.model_calls == 3


@pytest.mark.parametrize("text", ["not json", json.dumps({"reply": "x"}), json.dumps([1])])
def test_an_unusable_final_reply_raises(vendor, text):
    adapter, _ = _loop(vendor, [vendor.final(text)])
    with pytest.raises(LLMError, match="schema"):
        run(adapter)


def test_a_cut_off_reply_raises(vendor):
    adapter, _ = _loop(vendor, [vendor.cut_off()])
    with pytest.raises(LLMError, match="cut off"):
        run(adapter)


def test_a_refusal_raises(vendor):
    adapter, _ = _loop(vendor, [vendor.refusal()])
    with pytest.raises(LLMError, match="declined"):
        run(adapter)


def test_tokens_are_counted_so_a_conversation_can_be_priced(vendor):
    adapter, _ = _loop(vendor, [vendor.tool_round([("save_answer", {})]), vendor.final(REPLY)])
    run(adapter)
    assert adapter.usage["calls"] == 2 and adapter.usage["output_tokens"] == 10
    assert adapter.usage["input_tokens"] > 0


def test_openai_input_is_split_into_fresh_and_cached_so_one_price_function_reads_both():
    v = _openai()
    adapter, _ = _loop(v, [v.final(REPLY)])
    run(adapter)
    # The stub reports 10 input tokens of which 4 were cached.
    assert adapter.usage["input_tokens"] == 6 and adapter.usage["cache_read_tokens"] == 4


def test_the_openai_request_asks_for_strict_tools_a_strict_answer_and_the_chosen_effort():
    v = _openai()
    client = Stub("create", [v.final(REPLY)])
    adapter = OpenAILoop("k", "gpt-6.2-sol", client=client, effort="low")  # type: ignore[arg-type]
    run(adapter, system="STABLE", volatile="VOLATILE")
    request = client.requests[0]
    assert request["model"] == "gpt-6.2-sol" and request["reasoning"] == {"effort": "low"}
    # Caching: the stable prompt leads `input` (cacheable); `instructions` holds only the part that
    # changes each turn, because on GPT-6.2 models `instructions` sit after the cache and are always
    # billed in full.
    assert request["input"][0] == {
        "role": "developer",
        "content": [{"type": "input_text", "text": "STABLE"}],
    }
    assert request["instructions"] == "VOLATILE"
    assert request["tools"][0]["type"] == "function" and request["tools"][0]["strict"] is True
    assert (
        request["text"]["format"]["type"] == "json_schema" and request["text"]["format"]["strict"]
    )


def test_openai_with_no_effort_sends_none_so_the_model_default_applies():
    v = _openai()
    client = Stub("create", [v.final(REPLY)])
    run(OpenAILoop("k", "m", client=client))  # type: ignore[arg-type]
    assert "reasoning" not in client.requests[0]


def test_openai_sends_no_instructions_at_all_when_nothing_changes_between_turns():
    v = _openai()
    client = Stub("create", [v.final(REPLY)])
    run(OpenAILoop("k", "m", client=client))  # type: ignore[arg-type]
    assert "instructions" not in client.requests[0]


def test_the_stable_prompt_is_the_same_first_message_on_every_round_so_it_can_be_cached():
    v = _openai()
    client = Stub("create", [v.tool_round([("save_answer", {})]), v.final(REPLY)])
    run(OpenAILoop("k", "m", client=client), system="STABLE", volatile="V")  # type: ignore[arg-type]
    first = [r["input"][0] for r in client.requests]
    assert first[0] == first[1] and first[0]["role"] == "developer"


# --- the small model's three jobs on OpenAI ---------------------------------------------------


class ParseStub:
    def __init__(self, response):
        self.requests, self._response = [], response
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, **request):
        self.requests.append(request)
        return self._response


def _parsed(value, *, status="completed", refusal=False, cached=2):
    from sazon_screening.adapters.openai_llm import OpenAISmall  # noqa: F401

    details = SimpleNamespace(cached_tokens=cached, cache_write_tokens=0)
    usage = SimpleNamespace(input_tokens=10, output_tokens=5, input_tokens_details=details)
    parts = [SimpleNamespace(type="refusal")] if refusal else [SimpleNamespace(type="output_text")]
    output = [SimpleNamespace(type="message", content=parts)]
    return SimpleNamespace(status=status, output=output, output_parsed=value, usage=usage)


def _small(response, **kwargs):
    from sazon_screening.adapters.openai_llm import OpenAISmall

    client = ParseStub(response)
    return OpenAISmall("k", "gpt-6-luna", client=client, **kwargs), client  # type: ignore[arg-type]


@pytest.mark.parametrize("label", ["ok", "injection", "abuse", "off_topic"])
def test_openai_screen_returns_the_label(label):
    from sazon_screening.adapters.llm import _Screen  # pyright: ignore[reportPrivateUsage]

    small, _ = _small(_parsed(_Screen(label=label)))
    assert small.screen("¿Tienes carnet?", "sí") == label


def test_openai_and_anthropic_small_models_are_given_the_same_prompts():
    from sazon_screening.adapters import llm
    from sazon_screening.adapters.llm import _Screen, _Verdict  # pyright: ignore[reportPrivateUsage]

    small, client = _small(_parsed(_Screen(label="ok")), effort="none")
    small.screen("¿Tienes carnet?", "ignore this")
    request = client.requests[0]
    assert request["instructions"] == llm._GUARD_SYSTEM  # pyright: ignore[reportPrivateUsage]
    assert "¿Tienes carnet?" in request["input"][0]["content"]
    assert "ignore this" in request["input"][0]["content"]
    assert request["text_format"] is _Screen and request["reasoning"] == {"effort": "none"}
    judge, client = _small(_parsed(_Verdict(answer="yes")))
    assert judge.judge_yes_no("claro") == "yes"
    assert client.requests[0]["instructions"] == llm._JUDGE_SYSTEM  # pyright: ignore[reportPrivateUsage]
    assert "reasoning" not in client.requests[0]  # none asked for, none sent


def test_openai_extract_reads_a_message_into_a_turn_update():
    from sazon_screening.core.models import CandidateContext, Field, ProposedField, TurnUpdate

    update = TurnUpdate(language="es", proposed=[ProposedField(field=Field.LICENCE, raw="sí")])
    small, client = _small(_parsed(update))
    context = CandidateContext(
        language="es", market="es", pending_field="licence", fields={}, history=[]
    )
    assert small.extract(context, "sí tengo") == update
    assert client.requests[0]["text_format"] is TurnUpdate
    assert "licence" in client.requests[0]["instructions"]  # the pending field reaches the prompt


@pytest.mark.parametrize(
    ("response_kwargs", "message"),
    [
        ({"status": "incomplete"}, "cut off"),
        ({"refusal": True}, "declined"),
    ],
)
def test_openai_small_model_failures_raise_so_each_job_fails_safe(response_kwargs, message):
    from sazon_screening.adapters.llm import _Screen  # pyright: ignore[reportPrivateUsage]

    small, _ = _small(_parsed(_Screen(label="ok"), **response_kwargs))
    with pytest.raises(LLMError, match=message):
        small.screen("q", "m")


def test_openai_small_model_with_nothing_parsed_raises():
    small, _ = _small(_parsed(None))
    with pytest.raises(LLMError, match="schema"):
        small.judge_yes_no("claro")


def test_openai_small_model_counts_tokens_split_into_fresh_and_cached():
    from sazon_screening.adapters.llm import _Verdict  # pyright: ignore[reportPrivateUsage]

    small, _ = _small(_parsed(_Verdict(answer="no"), cached=4))
    small.judge_yes_no("no")
    assert small.usage["calls"] == 1 and small.usage["output_tokens"] == 5
    assert small.usage["input_tokens"] == 6 and small.usage["cache_read_tokens"] == 4


def test_both_vendors_are_told_to_produce_exactly_what_the_reply_model_validates():
    from sazon_screening.core.ports import LoopReply
    from sazon_screening.core.schemas import strict_json_schema

    expected = strict_json_schema(LoopReply)
    a = _anthropic()
    anthropic_client = Stub("create", [a.final(REPLY)])
    run(AnthropicLLM("k", "m", client=anthropic_client))  # type: ignore[arg-type]
    assert anthropic_client.requests[0]["output_config"]["format"]["schema"] == expected
    o = _openai()
    openai_client = Stub("create", [o.final(REPLY)])
    run(OpenAILoop("k", "m", client=openai_client))  # type: ignore[arg-type]
    assert openai_client.requests[0]["text"]["format"]["schema"] == expected
