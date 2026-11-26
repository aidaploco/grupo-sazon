"""The silence rules: when an applicant is stalled, nudged or abandoned. Pure, so they run on dates."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from sazon_screening.core.lines import LINES
from sazon_screening.core.models import ConversationRecord
from sazon_screening.core.silence import (
    Abandon,
    Nudge,
    SilencePolicy,
    Stall,
    decide,
    in_quiet_hours,
)
from sazon_screening.core.states import State

POLICY = SilencePolicy()
MIN, HOUR = timedelta(minutes=1), timedelta(hours=1)
# 12:00 in Madrid (11:00 UTC in November): a time when nothing is quiet.
NOON_MADRID = datetime(2026, 11, 24, 11, 0, tzinfo=UTC)


def record(
    state: State = State.IN_PROGRESS,
    *,
    silent: timedelta,
    now: datetime = NOON_MADRID,
    consented: bool = True,
    nudges: int = 0,
    market: str = "es",
    language: str = "es",
    since: bool = True,
) -> ConversationRecord:
    return ConversationRecord(
        id=uuid4(),
        candidate_id=uuid4(),
        channel="web",
        market=market,  # type: ignore[arg-type]
        state=state,
        consented_at=now - silent - HOUR if consented else None,
        pending_since=now - silent if since else None,
        nudges_sent=nudges,
        language=language,  # type: ignore[arg-type]
        started_at=now - silent - HOUR,
    )


# --- stalling ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("silent", "stalls"),
    [(9 * MIN + timedelta(seconds=59), False), (10 * MIN, True), (3 * HOUR, True)],
)
def test_ten_minutes_without_a_reply_stalls_a_conversation(silent, stalls):
    assert decide(record(silent=silent), NOON_MADRID, POLICY) == (Stall() if stalls else None)


def test_a_conversation_that_has_not_consented_stalls_too_but_is_never_nudged():
    waiting = record(silent=11 * MIN, consented=False)
    assert decide(waiting, NOON_MADRID, POLICY) == Stall()
    stalled = record(State.STALLED, silent=5 * HOUR, consented=False)
    assert decide(stalled, NOON_MADRID, POLICY) is None  # no permission to contact them yet
    assert (
        decide(record(State.STALLED, silent=73 * HOUR, consented=False), NOON_MADRID, POLICY)
        == Abandon()
    )


@pytest.mark.parametrize(
    "state", [State.NEW, State.QUALIFIED, State.DISQUALIFIED, State.NEEDS_REVIEW, State.ABANDONED]
)
def test_other_states_are_left_alone(state):
    assert decide(record(state, silent=100 * HOUR), NOON_MADRID, POLICY) is None


def test_a_conversation_with_no_question_outstanding_is_left_alone():
    assert decide(record(silent=100 * HOUR, since=False), NOON_MADRID, POLICY) is None


# --- nudging -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("silent", "sent", "expected_index"),
    [
        (3 * HOUR + 59 * MIN, 0, None),  # not yet
        (4 * HOUR, 0, 1),  # the first nudge
        (5 * HOUR, 1, None),  # already sent; the second is not due
        (24 * HOUR - MIN, 1, None),
        (24 * HOUR, 1, 2),  # the second nudge
        (30 * HOUR, 2, None),  # both sent: nothing more until it is abandoned
    ],
)
def test_nudges_come_at_four_and_twenty_four_hours_once_each(silent, sent, expected_index):
    action = decide(record(State.STALLED, silent=silent, nudges=sent), NOON_MADRID, POLICY)
    if expected_index is None:
        assert action is None
    else:
        assert isinstance(action, Nudge) and action.index == expected_index and action.skipped == 0
        assert action.line_id == f"nudge_{expected_index}" and action.language == "es"


def test_a_nudge_uses_the_applicants_language_and_market_wording():
    noon_mexico = datetime(2026, 11, 24, 18, 0, tzinfo=UTC)  # 12:00 in Mexico City
    mx = record(State.STALLED, silent=5 * HOUR, language="en", market="mx", now=noon_mexico)
    en = decide(mx, noon_mexico, POLICY)
    assert isinstance(en, Nudge) and en.body == LINES["en"]["nudge_1"].replace("licence", "license")
    es = decide(record(State.STALLED, silent=5 * HOUR), NOON_MADRID, POLICY)
    assert isinstance(es, Nudge) and es.body == LINES["es"]["nudge_1"]


def test_a_nudge_is_a_statement_not_a_yes_no_question():
    # A "sí" in reply to a question could be read as the answer to whatever was pending.
    for language in ("es", "en"):
        for number in (1, 2):
            assert "?" not in LINES[language][f"nudge_{number}"].replace("¿", "")


# --- quiet hours ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("utc_hour", "quiet"),
    [(19, False), (20, True), (23, True), (3, True), (6, True), (7, False)],
)  # Madrid is UTC+1 in November: 20:30 UTC is 21:30 there, 06:30 UTC is 07:30
def test_quiet_hours_in_madrid_are_21_to_08_local(utc_hour, quiet):
    now = datetime(2026, 11, 24, utc_hour, 30, tzinfo=UTC)
    assert in_quiet_hours(now, "es", POLICY) is quiet


def test_mexico_city_quiet_hours_follow_its_own_clock():
    # 22:30 UTC is 23:30 in Madrid (quiet) and 16:30 in Mexico City (not quiet).
    afternoon_there = datetime(2026, 11, 24, 22, 30, tzinfo=UTC)
    assert in_quiet_hours(afternoon_there, "es", POLICY)
    assert not in_quiet_hours(afternoon_there, "mx", POLICY)
    # 03:30 UTC is 21:30 in Mexico City (UTC-6): quiet there too. 14:30 UTC is 08:30: not.
    assert in_quiet_hours(datetime(2026, 11, 25, 3, 30, tzinfo=UTC), "mx", POLICY)
    assert not in_quiet_hours(datetime(2026, 11, 24, 14, 30, tzinfo=UTC), "mx", POLICY)


def test_daylight_saving_moves_the_quiet_window_in_utc():
    winter = datetime(2026, 1, 15, 20, 30, tzinfo=UTC)  # 21:30 in Madrid (UTC+1)
    summer = datetime(2026, 7, 15, 20, 30, tzinfo=UTC)  # 22:30 in Madrid (UTC+2)
    assert in_quiet_hours(winter, "es", POLICY) and in_quiet_hours(summer, "es", POLICY)
    assert in_quiet_hours(datetime(2026, 7, 15, 19, 30, tzinfo=UTC), "es", POLICY)  # 21:30
    assert not in_quiet_hours(datetime(2026, 1, 15, 19, 30, tzinfo=UTC), "es", POLICY)  # 20:30


def test_a_due_nudge_waits_for_the_morning():
    night = datetime(2026, 11, 24, 21, 0, tzinfo=UTC)  # 22:00 in Madrid
    waiting = record(State.STALLED, silent=5 * HOUR, now=night)
    assert decide(waiting, night, POLICY) is None
    morning = datetime(2026, 11, 25, 7, 30, tzinfo=UTC)  # 08:30 in Madrid
    late = record(State.STALLED, silent=night - (night - 5 * HOUR) + (morning - night), now=morning)
    action = decide(late, morning, POLICY)
    assert isinstance(action, Nudge) and action.index == 1  # still inside the grace window


def test_stalling_and_abandoning_happen_at_any_hour():
    night = datetime(2026, 11, 24, 23, 0, tzinfo=UTC)  # 00:00 in Madrid
    assert decide(record(silent=20 * MIN, now=night), night, POLICY) == Stall()
    assert decide(record(State.STALLED, silent=80 * HOUR, now=night), night, POLICY) == Abandon()


# --- the worker was down, or the grace window ----------------------------------------------------


def test_a_nudge_whose_moment_has_passed_is_skipped_not_sent_late():
    # 20 h of silence and no nudge sent: the 4 h nudge is 16 h overdue (grace is 12 h), and the 24 h one is not due.
    assert decide(record(State.STALLED, silent=20 * HOUR), NOON_MADRID, POLICY) is None
    # 30 h: the first is long gone, the second is due: send only the second, counting the first as sent.
    action = decide(record(State.STALLED, silent=30 * HOUR), NOON_MADRID, POLICY)
    assert isinstance(action, Nudge) and action.index == 2 and action.skipped == 1
    # Past both windows: nothing to send.
    assert decide(record(State.STALLED, silent=40 * HOUR), NOON_MADRID, POLICY) is None


def test_abandonment_beats_a_pending_nudge():
    assert decide(record(State.STALLED, silent=72 * HOUR), NOON_MADRID, POLICY) == Abandon()
    assert (
        decide(record(State.STALLED, silent=71 * HOUR + 59 * MIN, nudges=2), NOON_MADRID, POLICY)
        is None
    )


# --- the policy itself ---------------------------------------------------------------------------


def test_a_policy_cannot_ask_for_a_nudge_that_has_no_wording():
    with pytest.raises(ValueError, match="no wording"):
        SilencePolicy(nudge_after=(HOUR, 2 * HOUR, 3 * HOUR))
    with pytest.raises(ValueError, match="in order"):
        SilencePolicy(nudge_after=(24 * HOUR, 4 * HOUR))
