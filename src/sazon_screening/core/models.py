"""Typed data that crosses the seams: model output in, stored state out.

`TurnUpdate` is the only thing the LLM hands back, and it is deliberately narrow:
raw text per field, never a decision. Anything not in `Field` (age, nationality,
gender, family status) cannot be expressed, so it cannot be stored (Phase 1 §6).
"""

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, JsonValue

from sazon_screening.core.states import Reason, State

Lang = Literal["es", "en"]
Market = Literal["es", "mx"]
Confidence = Literal["high", "medium", "low"]


class Field(StrEnum):
    LICENCE = "licence"
    CITY = "city"
    AVAILABILITY = "availability"
    SCHEDULE = "schedule"
    EXPERIENCE_YEARS = "experience_years"
    EXPERIENCE_PLATFORM = "experience_platform"
    START_DATE = "start_date"
    NAME = "name"


# Phase 1 §2: licence first (cheapest disqualifier), name late (so rejected
# candidates share as little as possible).
FIELD_ORDER: tuple[Field, ...] = (
    Field.LICENCE,
    Field.CITY,
    Field.AVAILABILITY,
    Field.SCHEDULE,
    Field.EXPERIENCE_YEARS,
    Field.EXPERIENCE_PLATFORM,
    Field.START_DATE,
    Field.NAME,
)

# pending_field values that are not fields.
READBACK = "readback"


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProposedField(_Strict):
    field: Field
    raw: str  # what the candidate said, lightly cleaned; code does the parsing
    confidence: Confidence = "high"
    ambiguous: bool = False


class TurnUpdate(_Strict):
    language: Lang
    proposed: list[ProposedField] = []
    asks_field: Field | None = None
    # Kept for later: it is only sent once output checks exist (M4). Until then
    # every reply is a canonical line.
    reply_draft: str = ""


class FieldStatus(StrEnum):
    VALID = "valid"
    NEEDS_REVIEW = "needs_review"


class FieldValue(_Strict):
    value: JsonValue
    status: FieldStatus
    raw: str
    note: str | None = None
    # Set when a person, not the candidate, put this value here. The summary says so.
    edited_by: Literal["recruiter"] | None = None


class HistoryItem(_Strict):
    role: Literal["candidate", "agent"]
    text: str


class CandidateContext(_Strict):
    """Everything the model is allowed to see for one turn. No phone, no ids."""

    language: Lang
    market: Market
    pending_field: str | None
    fields: dict[Field, FieldValue]
    history: list[HistoryItem]


class ConversationRecord(_Strict):
    id: UUID
    candidate_id: UUID
    channel: str
    market: Market
    state: State
    consented_at: datetime | None = None
    outcome_reason: Reason | None = None
    pending_field: str | None = None
    # A decision waiting on a yes/no, e.g. "confirm_city:Madrid" or "out_of_area:Lima".
    pending_outcome: str | None = None
    pending_since: datetime | None = None
    language: Lang = "es"
    fields: dict[Field, FieldValue] = {}
    reask_counts: dict[str, int] = {}
    notes: list[str] = []
    flagged: bool = False
    disposition: str | None = None
    nudges_sent: int = 0
    version: int = 0
    started_at: datetime
    ended_at: datetime | None = None


class MessageRecord(BaseModel):
    # A view of a database row, so columns it does not model are ignored.
    model_config = ConfigDict(extra="ignore")

    id: UUID
    direction: Literal["in", "out"]
    turn: int
    body: str
    line_id: str | None = None
    language: Lang | None = None
    created_at: datetime
    processed_at: datetime | None = None


class InboundResult(_Strict):
    message_id: UUID
    turn: int
    duplicate: bool
    processed: bool
    created_at: datetime
    stored_reply: str | None = None  # the reply already sent for a processed duplicate


class FieldWrite(_Strict):
    """One row for the insert-only field_history, and the new current value."""

    field: Field
    value: FieldValue
    source: Literal["candidate", "correction", "recruiter"] = "candidate"
    outcome: str


class OutboundMessage(_Strict):
    body: str
    line_id: str | None
    language: Lang
    delivery_key: str


class TurnCommit(_Strict):
    """Everything one turn changes, applied in a single transaction."""

    conversation_id: UUID
    expected_state: State
    expected_version: int
    new_state: State | None = None  # None: stay in the same state
    trigger: str = "turn"
    actor: str = "agent"
    outcome_reason: Reason | None = None
    consented_at: datetime | None = None
    pending_field: str | None = None
    pending_outcome: str | None = None
    language: Lang
    market: Market | None = None  # set when the city they live in belongs to the other market
    reask_counts: dict[str, int]
    notes: list[str] = []
    flagged: bool = False
    field_writes: list[FieldWrite] = []
    inbound_message_id: UUID | None = None
    outbound: OutboundMessage | None = None
    # Consent declined: the candidate said no to being stored, so their messages' text is blanked in
    # the same transaction. The row, the transition and our own reply stay (the record that a
    # conversation happened and ended).
    erase_candidate_text: bool = False
    # How the turn ran, for the behind-the-scenes view. Stored with the turn, never read by it.
    trace: dict[str, Any] | None = None


class CommitResult(_Strict):
    ok: bool  # False: someone else moved the conversation first
    record: ConversationRecord | None = None
