import pytest

from sazon_screening.core.states import (
    REASON_STATE,
    TERMINAL,
    TRANSITIONS,
    IllegalTransition,
    Reason,
    State,
    transition,
)

# Phase 1 §2, written out independently of the implementation so a change to the
# table has to be a deliberate change here too.
EXPECTED = {
    State.NEW: {State.IN_PROGRESS},
    State.IN_PROGRESS: {
        State.QUALIFIED,
        State.DISQUALIFIED,
        State.NEEDS_REVIEW,
        State.STALLED,
        State.ABANDONED,
    },
    State.STALLED: {State.IN_PROGRESS, State.ABANDONED},
    State.QUALIFIED: set(),
    State.DISQUALIFIED: set(),
    State.NEEDS_REVIEW: set(),
    State.ABANDONED: set(),
}


def test_table_matches_phase_1():
    assert {s: set(t) for s, t in TRANSITIONS.items()} == EXPECTED


def test_every_state_has_a_row():
    assert set(TRANSITIONS) == set(State)


def test_terminal_states_are_exactly_the_four_that_end_a_conversation():
    ends_a_conversation = {
        State.QUALIFIED,
        State.DISQUALIFIED,
        State.NEEDS_REVIEW,
        State.ABANDONED,
    }
    assert ends_a_conversation == TERMINAL


@pytest.mark.parametrize(("current", "target"), [(s, t) for s, ts in EXPECTED.items() for t in ts])
def test_legal_moves_return_the_target(current, target):
    assert transition(current, target) is target


ILLEGAL = [(s, t) for s in State for t in State if t not in EXPECTED[s]]


@pytest.mark.parametrize(("current", "target"), ILLEGAL)
def test_every_other_move_raises(current, target):
    with pytest.raises(IllegalTransition):
        transition(current, target)


def test_staying_put_is_not_a_transition():
    with pytest.raises(IllegalTransition):
        transition(State.IN_PROGRESS, State.IN_PROGRESS)


def test_every_reason_maps_to_a_terminal_state():
    assert set(REASON_STATE) == set(Reason)
    assert all(state in TERMINAL for state in REASON_STATE.values())
