"""The second vendor, for the model comparison: OpenAI's Responses API as the agent's tool loop.

`OpenAILoop` is the agent's tool loop (`ToolLoop.run_tools`). `OpenAISmall` does the small model's
three jobs (the consent judge, the safety-net read, the input guard) with the same prompts as the
Anthropic version, so either vendor can fill that seat. The loop keeps the same rules as the
Anthropic one, because the code around it does not know which vendor it is talking to: one shared
deadline with no hidden retries, tool calls answered through the same `execute`, an early stop when
the message is fixed text, and anything unusable raised as `LLMError` so the turn falls back to a
fixed line.

Caching: on GPT-6.2 models the top-level `instructions` are appended after `input`, beyond every
cache breakpoint, and are billed at the full input rate on every request. So the stable prompt
goes in a developer message at the start of `input` (part of the cached prefix) and only what
changes each turn goes in `instructions`. The first model comparison ran with everything in
`instructions` and saw no cache reads at all on gpt-6.2-sol.

Checked against the docs and a live probe on 2026-11-25: the Responses API takes function tools and
a strict JSON-schema final answer in the same request; `gpt-6.2-sol` rejects reasoning effort
`none`, while `gpt-6-luna` and `gpt-6.1-terra` accept it.
"""

import json
import time
from collections.abc import Callable
from typing import Any

import openai
from pydantic import BaseModel

from sazon_screening.adapters.llm import (
    _GUARD_SYSTEM,  # pyright: ignore[reportPrivateUsage]
    _JUDGE_SYSTEM,  # pyright: ignore[reportPrivateUsage]
    LLMError,
    _Screen,  # pyright: ignore[reportPrivateUsage]
    _Verdict,  # pyright: ignore[reportPrivateUsage]
)
from sazon_screening.core.models import CandidateContext, HistoryItem, TurnUpdate
from sazon_screening.core.ports import GuardLabel, LoopReply, LoopStats, ToolSpec, YesNo
from sazon_screening.core.prompts import extraction_system_prompt

_REPLY_FORMAT: dict[str, Any] = {
    "format": {
        "type": "json_schema",
        "name": "reply",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "reply": {"type": "string"},
                "asks_field": {"type": ["string", "null"]},
                "language": {"type": "string", "enum": ["es", "en"]},
            },
            "required": ["reply", "asks_field", "language"],
            "additionalProperties": False,
        },
    }
}
# Reasoning tokens count against this, so it is generous (the Anthropic loop uses 2048).
_MAX_OUTPUT_TOKENS = 4096


class OpenAILoop:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: openai.OpenAI | None = None,
        timeout: float = 10.0,
        effort: str | None = None,
    ):
        self._model = model
        self._effort = effort
        # The same counters as the Anthropic adapter, so one cost function reads both. OpenAI's
        # `input_tokens` includes cached tokens; here they are split out, as Anthropic reports them.
        self.usage = {
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
            "timeouts": 0,
        }
        self._client = client or openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=0)

    def _count(self, response: Any) -> tuple[int, int]:
        usage = response.usage
        cached = getattr(usage.input_tokens_details, "cached_tokens", 0) or 0
        written = getattr(usage.input_tokens_details, "cache_write_tokens", 0) or 0
        self.usage["calls"] += 1
        self.usage["input_tokens"] += usage.input_tokens - cached - written
        self.usage["output_tokens"] += usage.output_tokens  # reasoning tokens are billed as output
        self.usage["cache_read_tokens"] += cached
        self.usage["cache_write_tokens"] += written
        return usage.input_tokens, usage.output_tokens

    def run_tools(
        self,
        *,
        system: str,
        messages: list[HistoryItem],
        tools: list[ToolSpec],
        execute: Callable[[str, dict[str, Any]], str],
        max_rounds: int,
        volatile: str = "",
        deadline_s: float | None = None,
        stats: LoopStats | None = None,
        should_stop: Callable[[], bool] | None = None,
    ) -> tuple[LoopReply, LoopStats]:
        chat: list[Any] = [
            {"role": "user" if m.role == "candidate" else "assistant", "content": m.text}
            for m in messages
        ]
        if not chat or chat[0]["role"] != "user":
            chat.insert(0, {"role": "user", "content": "(el candidato abre el chat)"})
        # The stable prompt leads the input, so it is part of the cached prefix.
        wire: list[Any] = [
            {"role": "developer", "content": [{"type": "input_text", "text": system}]},
            *chat,
        ]
        tool_defs: list[Any] = [
            {
                "type": "function",
                "name": t.name,
                "description": t.description,
                "parameters": t.input_schema,
                "strict": True,
            }
            for t in tools
        ]
        options: dict[str, Any] = {"text": _REPLY_FORMAT, "max_output_tokens": _MAX_OUTPUT_TOKENS}
        if volatile:  # what changes every turn: after the cache, so it never breaks it
            options["instructions"] = volatile
        if self._effort:
            options["reasoning"] = {"effort": self._effort}
        stats = stats if stats is not None else LoopStats()
        started = time.monotonic()
        for _ in range(max_rounds):
            stats.seconds = time.monotonic() - started
            client = self._client
            if deadline_s is not None:
                remaining = deadline_s - (time.monotonic() - started)
                if remaining <= 0.3:
                    self.usage["timeouts"] += 1
                    raise LLMError("deadline")
                client = self._client.with_options(timeout=remaining, max_retries=0)
            try:
                response = client.responses.create(
                    model=self._model,
                    tools=tool_defs,
                    input=wire,
                    **options,
                )
            except openai.APITimeoutError as exc:
                self.usage["timeouts"] += 1
                raise LLMError("deadline") from exc
            tokens_in, tokens_out = self._count(response)
            stats.model_calls += 1
            stats.input_tokens += tokens_in
            stats.output_tokens += tokens_out
            if response.status == "incomplete":
                raise LLMError("the reply was cut off")
            if any(
                part.type == "refusal"
                for item in response.output
                if item.type == "message"
                for part in item.content
            ):
                raise LLMError("the model declined to answer")
            calls = [item for item in response.output if item.type == "function_call"]
            if not calls:
                stats.seconds = time.monotonic() - started
                try:
                    return LoopReply.model_validate(json.loads(response.output_text)), stats
                except ValueError as exc:
                    raise LLMError("the reply did not match the schema") from exc
            # Everything the model produced goes back unchanged (reasoning items included), then
            # one output per call.
            wire += response.output
            for call in calls:
                try:
                    parsed = json.loads(call.arguments)
                except ValueError:
                    parsed = {}
                args = parsed if isinstance(parsed, dict) else {}
                output = execute(call.name, args)
                stats.tool_calls.append((call.name, args, output))
                wire.append(
                    {"type": "function_call_output", "call_id": call.call_id, "output": output}
                )
            if should_stop is not None and should_stop():
                stats.seconds = time.monotonic() - started
                return LoopReply(reply="", asks_field=None, language="es"), stats
        stats.seconds = time.monotonic() - started
        raise LLMError("the model did not finish within the allowed rounds")


_SMALL_MAX_OUTPUT_TOKENS = 1500  # the verdict is short, but reasoning (when on) counts too


class OpenAISmall:
    """The small model's three jobs on OpenAI: read a message (`extract`), judge a yes or no
    (`judge_yes_no`), and screen for injection and abuse (`screen`). Same prompts, same schemas,
    same failure rules as the Anthropic adapter: anything unusable raises `LLMError`."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: openai.OpenAI | None = None,
        timeout: float = 30.0,
        effort: str | None = None,
    ):
        self._model = model
        self._effort = effort
        self.usage = {
            "calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
            "timeouts": 0,
        }
        self._client = client or openai.OpenAI(api_key=api_key, timeout=timeout, max_retries=2)

    def _parse[T: BaseModel](self, system: str, user: str, expected: type[T]) -> T:
        options: dict[str, Any] = {}
        if self._effort:
            options["reasoning"] = {"effort": self._effort}
        response = self._client.responses.parse(
            model=self._model,
            instructions=system,
            input=[{"role": "user", "content": user}],
            text_format=expected,
            max_output_tokens=_SMALL_MAX_OUTPUT_TOKENS,
            **options,
        )
        usage = response.usage
        if usage is not None:
            cached = getattr(usage.input_tokens_details, "cached_tokens", 0) or 0
            written = getattr(usage.input_tokens_details, "cache_write_tokens", 0) or 0
            self.usage["calls"] += 1
            self.usage["input_tokens"] += usage.input_tokens - cached - written
            self.usage["output_tokens"] += usage.output_tokens
            self.usage["cache_read_tokens"] += cached
            self.usage["cache_write_tokens"] += written
        if response.status == "incomplete":
            raise LLMError("the reply was cut off")
        if any(
            part.type == "refusal"
            for item in response.output
            if item.type == "message"
            for part in item.content
        ):
            raise LLMError("the model declined to answer")
        parsed = response.output_parsed
        if not isinstance(parsed, expected):
            raise LLMError("the reply did not match the schema")
        return parsed

    def extract(self, context: CandidateContext, message: str) -> TurnUpdate:
        return self._parse(extraction_system_prompt(context), message, TurnUpdate)

    def judge_yes_no(self, text: str) -> YesNo:
        return self._parse(_JUDGE_SYSTEM, text, _Verdict).answer

    def screen(self, question: str, message: str) -> GuardLabel:
        user = f"Assistant's last question: {question}\n\nApplicant's message: {message}"
        return self._parse(_GUARD_SYSTEM, user, _Screen).label
