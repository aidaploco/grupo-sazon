import pytest

from sazon_screening.core.outcomes import MAX_REASKS, RULES, Next, Outcome, decide
from sazon_screening.core.states import REASON_STATE, State


def test_every_outcome_has_a_rule():
    # The test that matters most here: a new Outcome without a rule fails this,
    # so an answer can never be classified and then have no consequence.
    assert set(RULES) == set(Outcome)


@pytest.mark.parametrize("outcome", list(Outcome))
def test_rule_is_internally_consistent(outcome):
    rule = RULES[outcome]
    if rule.next is Next.REASK:
        assert rule.line_id, "a re-ask needs a line"
        assert 1 <= rule.max_reasks <= MAX_REASKS
        assert rule.on_exhausted in {Next.HAND_OFF, Next.MARK_AND_CONTINUE}
    else:
        assert rule.max_reasks == 0
        assert rule.on_exhausted is None
    if rule.next in {Next.DISQUALIFY, Next.HAND_OFF, Next.CONFIRM}:
        assert rule.line_id
    if rule.next is Next.DISQUALIFY:
        assert rule.reason and REASON_STATE[rule.reason] is State.DISQUALIFIED
    if rule.next is Next.HAND_OFF or rule.on_exhausted is Next.HAND_OFF:
        assert rule.reason and REASON_STATE[rule.reason] is State.NEEDS_REVIEW
    if rule.on_exhausted is Next.MARK_AND_CONTINUE:
        assert rule.reason and REASON_STATE[rule.reason] is State.NEEDS_REVIEW


def test_licence_no_disqualifies_immediately():
    assert decide(Outcome.LICENCE_NO, 0) is Next.DISQUALIFY
    assert decide(Outcome.LICENCE_NO, 5) is Next.DISQUALIFY


def test_licence_in_process_goes_to_a_human_immediately():
    assert decide(Outcome.LICENCE_IN_PROCESS, 0) is Next.HAND_OFF


def test_ambiguous_licence_gets_two_clarifying_questions_then_a_human():
    assert [decide(Outcome.AMBIGUOUS_LICENCE, n) for n in range(3)] == [
        Next.REASK,
        Next.REASK,
        Next.HAND_OFF,
    ]


@pytest.mark.parametrize("outcome", [Outcome.UNREADABLE_LICENCE, Outcome.UNREADABLE_CITY])
def test_unreadable_licence_or_city_hands_off_after_the_reask_limit(outcome):
    assert [decide(outcome, n) for n in range(MAX_REASKS + 1)] == [
        *[Next.REASK] * MAX_REASKS,
        Next.HAND_OFF,
    ]


@pytest.mark.parametrize(
    "outcome",
    [
        Outcome.INVALID_NAME,
        Outcome.AMBIGUOUS_SCHEDULE,
        Outcome.INVALID_EXPERIENCE,
        Outcome.INVALID_START_DATE,
        Outcome.DATE_IN_PAST,
    ],
)
def test_other_fields_are_marked_and_the_flow_continues(outcome):
    assert [decide(outcome, n) for n in range(MAX_REASKS + 1)] == [
        *[Next.REASK] * MAX_REASKS,
        Next.MARK_AND_CONTINUE,
    ]


def test_availability_gets_two_reasks_then_the_flow_continues():
    # "just a one-time gig" fits no option: asking a fifth time would not change that.
    assert [decide(Outcome.AMBIGUOUS_AVAILABILITY, n) for n in range(3)] == [
        Next.REASK,
        Next.REASK,
        Next.MARK_AND_CONTINUE,
    ]


def test_valid_answers_are_accepted_no_matter_how_often_we_asked():
    assert decide(Outcome.OK, 2) is Next.ACCEPT
    assert decide(Outcome.DATE_FAR_OUT, 0) is Next.ACCEPT_WITH_NOTE


def test_out_of_area_and_fuzzy_city_are_confirmed_not_decided():
    assert decide(Outcome.NOT_IN_SERVICE_AREA, 0) is Next.CONFIRM
    assert decide(Outcome.FUZZY_CITY, 0) is Next.CONFIRM
