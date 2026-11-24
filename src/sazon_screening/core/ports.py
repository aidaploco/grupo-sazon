"""The four seams between pure logic and the outside world.

`core/` talks to these protocols and never to a vendor, a database driver or the
system clock. That is what lets the whole flow run against a fake LLM and a fixed
clock in tests, and what keeps a vendor swap to one adapter file.

Everything is synchronous: the web layer runs handlers in a threadpool, the console
and the evals are plain loops, and a sync store keeps the transaction code readable.
"""

from datetime import datetime
from typing import Literal, Protocol
from uuid import UUID

from sazon_screening.core.models import (
    CandidateContext,
    CommitResult,
    ConversationRecord,
    InboundResult,
    MessageRecord,
    TurnCommit,
    TurnUpdate,
)

YesNo = Literal["yes", "no", "unclear"]


class Clock(Protocol):
    def now(self) -> datetime: ...


class LLM(Protocol):
    def extract(self, context: CandidateContext, message: str) -> TurnUpdate:
        """Read one candidate message. May raise; the caller retries once, then falls back."""
        ...

    def judge_yes_no(self, text: str) -> YesNo:
        """Classify a reply to a yes/no question. Only called when code cannot tell."""
        ...


class Store(Protocol):
    def create_conversation(
        self, *, channel: str, market: Literal["es", "mx"], phone_e164: str | None = None
    ) -> ConversationRecord: ...

    def get_conversation(self, conversation_id: UUID) -> ConversationRecord: ...

    def record_inbound(
        self, conversation_id: UUID, channel: str, external_message_id: str, body: str
    ) -> InboundResult:
        """Insert the candidate's message once; a repeat of the same id is reported."""
        ...

    def recent_messages(self, conversation_id: UUID, limit: int = 8) -> list[MessageRecord]: ...

    def next_turn(self, conversation_id: UUID) -> int: ...

    def commit_turn(self, commit: TurnCommit) -> CommitResult:
        """Apply a whole turn in one transaction, or report that another turn got there first."""
        ...


class MessagingChannel(Protocol):
    name: str

    def send(self, conversation_id: UUID, text: str) -> None: ...
