"""The conversation state machine: which states exist and which moves are legal.

Why a table and not if-statements spread through the flow: the table is the single
place that says what can happen, so it can be read in one glance, tested in full,
and checked at the one choke point (`transition`) that every state change goes
through. Anything not in the table is a bug, and it raises instead of silently
moving a candidate to a state Phase 1 never allowed.
"""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType


class State(StrEnum):
    NEW = "new"  # created, opening not sent yet
    IN_PROGRESS = "in_progress"  # the live conversation
    STALLED = "stalled"  # silent for 30 min (set by the sweeper, M5)
    QUALIFIED = "qualified"  # terminal: every field valid and confirmed
    DISQUALIFIED = "disqualified"  # terminal: no licence, or out of area
    NEEDS_REVIEW = "needs_review"  # terminal: a human has to look
    ABANDONED = "abandoned"  # terminal: consent declined, or silent too long


class Reason(StrEnum):
    """Why a conversation ended. Stored as `outcome_reason`, shown to recruiters."""

    NO_LICENCE = "no_licence"
    OUT_OF_AREA = "out_of_area"
    LICENCE_IN_PROCESS = "licence_in_process"
    AMBIGUOUS_LICENCE = "ambiguous_licence"
    UNREADABLE_LICENCE = "unreadable_licence"
    UNREADABLE_CITY = "unreadable_city"
    UNVALIDATED_FIELD = "unvalidated_field"
    CONSENT_DECLINED = "consent_declined"
    SILENCE = "silence"
    NO_PROGRESS = "no_progress"


# Each reason belongs to exactly one terminal state. Keeping this next to the
# transition table means a reason can never end up on the wrong kind of outcome.
REASON_STATE: Mapping[Reason, State] = MappingProxyType(
    {
        Reason.NO_LICENCE: State.DISQUALIFIED,
        Reason.OUT_OF_AREA: State.DISQUALIFIED,
        Reason.LICENCE_IN_PROCESS: State.NEEDS_REVIEW,
        Reason.AMBIGUOUS_LICENCE: State.NEEDS_REVIEW,
        Reason.UNREADABLE_LICENCE: State.NEEDS_REVIEW,
        Reason.UNREADABLE_CITY: State.NEEDS_REVIEW,
        Reason.UNVALIDATED_FIELD: State.NEEDS_REVIEW,
        Reason.NO_PROGRESS: State.NEEDS_REVIEW,
        Reason.CONSENT_DECLINED: State.ABANDONED,
        Reason.SILENCE: State.ABANDONED,
    }
)

# Phase 1 §2, unchanged. A terminal state is simply one with no exits, so adding a
# state with an empty set makes it terminal with no second list to keep in sync.
TRANSITIONS: Mapping[State, frozenset[State]] = MappingProxyType(
    {
        State.NEW: frozenset({State.IN_PROGRESS}),
        State.IN_PROGRESS: frozenset(
            {
                State.QUALIFIED,
                State.DISQUALIFIED,
                State.NEEDS_REVIEW,
                State.STALLED,
                State.ABANDONED,
            }
        ),
        State.STALLED: frozenset({State.IN_PROGRESS, State.ABANDONED}),
        State.QUALIFIED: frozenset(),
        State.DISQUALIFIED: frozenset(),
        State.NEEDS_REVIEW: frozenset(),
        State.ABANDONED: frozenset(),
    }
)

TERMINAL: frozenset[State] = frozenset(s for s, exits in TRANSITIONS.items() if not exits)


class IllegalTransition(ValueError):
    """Raised for any move the table does not allow, including staying put."""


def transition(current: State, target: State) -> State:
    """Return `target` if moving there from `current` is legal; raise otherwise."""
    if target not in TRANSITIONS[current]:
        raise IllegalTransition(f"{current.value} -> {target.value} is not allowed")
    return target
