"""Test doubles for the LLM and the clock, so whole conversations run with no network."""

from datetime import UTC, datetime

from sazon_screening.core.models import (
    CandidateContext,
    Confidence,
    Field,
    Lang,
    ProposedField,
    TurnUpdate,
)
from sazon_screening.core.ports import LoopReply, LoopStats, YesNo


class FakeClock:
    def __init__(self, now: datetime | None = None) -> None:
        # Tuesday 24 Nov 2026, 10:00 UTC (11:00 in Madrid, 04:00 in Mexico City).
        self._now = now or datetime(2026, 11, 24, 10, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def set(self, moment: datetime) -> None:
        self._now = moment


def update(
    *proposed: tuple[Field, str], language: Lang = "es", confidence: Confidence = "high"
) -> TurnUpdate:
    return TurnUpdate(
        language=language,
        proposed=[ProposedField(field=f, raw=r, confidence=confidence) for f, r in proposed],
    )


class ScriptedLLM:
    """Returns queued updates in order. Anything unexpected is recorded, not raised.

    It is recorded rather than raised because the turn code deliberately swallows model
    errors (retry, then fall back), so a raise here would be silently turned into a
    fallback reply. Tests assert `unexpected` is empty instead.
    """

    def __init__(self) -> None:
        self.updates: list[TurnUpdate | Exception] = []
        self.yes_no: list[YesNo] = []
        self.extract_calls: list[tuple[CandidateContext, str]] = []
        self.judge_calls: list[str] = []
        self.unexpected: list[str] = []

    def extract(self, context: CandidateContext, message: str) -> TurnUpdate:
        self.extract_calls.append((context, message))
        if not self.updates:
            self.unexpected.append(f"extract({message!r})")
            raise AssertionError("no scripted update")
        item = self.updates.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def judge_yes_no(self, text: str) -> YesNo:
        self.judge_calls.append(text)
        if not self.yes_no:
            self.unexpected.append(f"judge_yes_no({text!r})")
            return "unclear"
        return self.yes_no.pop(0)


class ScriptedToolLoop:
    """Plays a script for each turn: tool calls to make, then the final reply.

    Each script step is `(tool_calls, reply)` where `tool_calls` is a list of
    `(name, args)` and `reply` a `LoopReply` or an Exception to raise at the end.
    """

    def __init__(self) -> None:
        self.script: list[tuple[list[tuple[str, dict]], LoopReply | Exception]] = []
        self.results: list[list[str]] = []
        self.tools_offered: list[list[str]] = []
        self.systems: list[str] = []
        self.deadlines: list[float | None] = []
        self.stopped_early: list[bool] = []
        self.messages_seen: list[list] = []

    def run_tools(
        self,
        *,
        system,
        messages,
        tools,
        execute,
        max_rounds,
        volatile="",
        deadline_s=None,
        stats=None,
        should_stop=None,
    ):
        self.systems.append(system + volatile)
        self.deadlines.append(deadline_s)
        self.messages_seen.append(messages)
        self.tools_offered.append([t.name for t in tools])
        calls, reply = self.script.pop(0)
        stats = stats if stats is not None else LoopStats()
        stats.model_calls = 1 + bool(calls)
        outputs = []
        for name, args in calls:
            output = execute(name, args)
            outputs.append(output)
            stats.tool_calls.append((name, args, output))
        self.results.append(outputs)
        self.stopped_early.append(False)
        if should_stop is not None and calls and should_stop():
            self.stopped_early[-1] = True
            return LoopReply(reply="", asks_field=None, language="es"), stats
        if isinstance(reply, Exception):
            raise reply
        return reply, stats


class ScriptedGuard:
    """Returns queued labels (or raises queued exceptions), and records what it was shown."""

    def __init__(self, *labels, delay: float = 0.0) -> None:
        self.labels = list(labels)
        self.calls: list[tuple[str, str]] = []
        self.delay = delay

    def screen(self, question: str, message: str):
        self.calls.append((question, message))
        if self.delay:
            import time

            time.sleep(self.delay)
        item = self.labels.pop(0) if self.labels else "ok"
        if isinstance(item, Exception):
            raise item
        return item


def reply(text: str, asks: str | None, language: Lang = "es") -> LoopReply:
    return LoopReply(reply=text, asks_field=asks, language=language)
