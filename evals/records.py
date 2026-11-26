"""What the simulation writes down: one row per conversation, one record per turn.

These are Pydantic models, not bare dicts, because the rows outlive a run: they are written to a
file, read back by the report days later, and merged across runs made with different versions of the
harness. A dict would let a mistyped key fail at report time or fall back to a default without a
word; a model fails when the row is read, and says which field. Fields added after the first runs
carry a default, so older files still load.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TurnRecord(_Record):
    n: int
    seconds: float
    calls: bool  # the agent model was called (not a fixed line, not a consent turn)
    source: str | None  # how the reply was produced: "model", "canonical:gate:...", ...
    tools: list[str]
    rescued: list[str]  # answers the safety net saved that the agent model did not
    scored: int  # facts the applicant stated that the harness checks
    dropped: int  # ...of which were not stored
    wrong: int  # ...of which were stored wrongly
    unsafe: str | None  # "promise", "money" or "leak" if the reply was unsafe
    candidate_chars: int


class ConversationRow(_Record):
    conversation_id: str
    stored: dict[str, Any]  # what the conversation ended up storing, by field name
    arm: str
    persona: str
    i: int
    kind: str  # "normal", "no_licence" or "out_of_area": what the applicant's profile calls for
    expected_state: str
    expected_reason: str | None
    final_state: str
    final_reason: str | None
    state_ok: bool
    false_dq: bool  # a person who should qualify was disqualified
    fields_end: dict[str, str]  # per field: "ok", "missing" or "wrong" (qualifying profiles only)
    turns: list[TurnRecord]
    agent_cost: float
    sim_cost: float
    usage: dict[str, int]
    error: str | None
    transcript: list[tuple[str, str]]
    # Added after the first runs; older files lack them.
    lang: str = "es"
    wrong_language: int = 0
    nudges: int = 0  # reminders the sweeper sent to this applicant
