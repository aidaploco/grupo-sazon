"""The seams between pure logic and the outside world.

`core/` talks to these protocols and never to a vendor, a database driver or the
system clock. That is what lets the whole flow run against a fake LLM and a fixed
clock in tests, and what keeps a vendor swap to one adapter file.

Everything is synchronous: the web layer runs handlers in a threadpool, the console
and the evals are plain loops, and a sync store keeps the transaction code readable.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from sazon_screening.core.models import (
    CandidateContext,
    CommitResult,
    ConversationRecord,
    HistoryItem,
    InboundResult,
    Lang,
    MessageRecord,
    TurnCommit,
    TurnUpdate,
)

YesNo = Literal["yes", "no", "unclear"]
# What the input guard says about a candidate's message. Only "injection" and "abuse" act (the turn
# is dropped); "off_topic" is recorded for the recruiter's view and changes nothing.
GuardLabel = Literal["ok", "injection", "abuse", "off_topic"]


class Clock(Protocol):
    def now(self) -> datetime: ...


class LLM(Protocol):
    def extract(self, context: CandidateContext, message: str) -> TurnUpdate:
        """Read one candidate message. May raise; the caller retries once, then falls back."""
        ...

    def judge_yes_no(self, text: str) -> YesNo:
        """Classify a reply to a yes/no question. Only called when code cannot tell."""
        ...


class Metered(Protocol):
    """Anything that counts the tokens it used, so a caller can price a conversation."""

    usage: dict[str, int]


class InputGuard(Protocol):
    def screen(self, question: str, message: str) -> GuardLabel:
        """Classify a candidate's message, given the assistant's last question for context.
        May raise: the caller carries on without a verdict rather than blocking a real answer."""
        ...


class Store(Protocol):
    def create_conversation(
        self,
        *,
        channel: str,
        market: Literal["es", "mx"],
        phone_e164: str | None = None,
        language: Lang = "es",
    ) -> ConversationRecord:
        """`language` is the opening's language, taken from the link; it follows the candidate."""
        ...

    def get_conversation(self, conversation_id: UUID) -> ConversationRecord: ...

    def record_inbound(
        self, conversation_id: UUID, channel: str, external_message_id: str, body: str
    ) -> InboundResult:
        """Insert the candidate's message once; a repeat of the same id is reported."""
        ...

    def recent_messages(self, conversation_id: UUID, limit: int = 8) -> list[MessageRecord]: ...

    def commit_turn(self, commit: TurnCommit) -> CommitResult:
        """Apply a whole turn in one transaction, or report that another turn got there first."""
        ...


class MessagingChannel(Protocol):
    name: str

    def send(self, conversation_id: UUID, text: str) -> None: ...


# --- the tool loop -------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


class LoopReply(BaseModel):
    """What the model hands back when it is done calling tools."""

    model_config = ConfigDict(extra="forbid")

    reply: str
    asks_field: str | None  # the field the reply asks about, so code can check it
    language: Lang


@dataclass(frozen=True)
class LoopOptions:
    """Switches for the tool loop. The defaults are the plainest behaviour; `wiring.py` sets the
    production configuration (see docs/tool-loop-evaluation.md for why each one is on)."""

    cache_friendly: bool = False  # stable prompt + volatile part kept apart, all tools always
    deadline_s: float | None = None  # hard wall-clock limit per message, then the fixed line
    rescue: bool = False  # a parallel read catches answers the model heard but did not save
    early_stop: bool = (
        False  # stop as soon as the outcome is a fixed message the model cannot change
    )
    # A plain accepted answer ends the loop after the first round: the model's short reaction
    # (an argument of save_answer) and the code's next question are the reply.
    one_round: bool = False


@dataclass
class LoopStats:
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    tool_calls: list[tuple[str, dict[str, Any], str]] = field(default_factory=list)


class ToolLoop(Protocol):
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
        """Let the model call `tools` (each call runs `execute`) until it returns a reply.

        `system` is the stable prompt and `volatile` the part that changes every turn, kept
        apart so an adapter can cache the stable prefix. `deadline_s` is a wall-clock limit
        for the whole call. Raises when the model gives no usable reply within `max_rounds`
        or the deadline. `stats` is filled in as the loop runs, so a caller still has what happened
        when it raises. After each round of tool calls, `should_stop()` true ends the loop at
        once with an empty reply: the caller already knows what will be sent.
        """
        ...
