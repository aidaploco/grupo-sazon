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
from sazon_screening.core.ports import YesNo


class FakeClock:
    def __init__(self, now: datetime | None = None) -> None:
        # Tuesday 24 Nov 2026, 10:00 UTC (11:00 in Madrid, 04:00 in Mexico City).
        self._now = now or datetime(2026, 11, 24, 10, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now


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
