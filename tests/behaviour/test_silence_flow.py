"""Silence end to end: a real Postgres, the real sweep, and a clock the tests move by hand.

The database stamps `pending_since` with the real time, so each test sets it explicitly relative to a
fixed "now" (noon in Madrid), then runs the sweeper at that "now".
"""

from datetime import UTC, datetime, timedelta

import pytest

from sazon_screening.core.lines import LINES
from sazon_screening.core.models import Field
from sazon_screening.core.silence import SilencePolicy, decide
from sazon_screening.core.states import Reason, State
from tests.behaviour.test_loop import LoopChat, save
from tests.fakes import reply

ES = LINES["es"]
POLICY = SilencePolicy()
NOON = datetime(2026, 11, 24, 11, 0, tzinfo=UTC)  # 12:00 in Madrid, 05:00 in Mexico City
HOUR, MIN = timedelta(hours=1), timedelta(minutes=1)


def silent_for(chat: LoopChat, how_long: timedelta, now: datetime = NOON) -> None:
    chat.execute(
        "UPDATE conversations SET pending_since = %s WHERE id = %s", (now - how_long, chat.id)
    )


def sweep(chat: LoopChat, now: datetime = NOON):
    return chat.store.sweep(  # type: ignore[attr-defined]
        lambda record: decide(record, now, POLICY),
        due_before=now - POLICY.stall_after,
        in_flight_after=now - timedelta(seconds=60),
    )


def nudges(chat: LoopChat) -> list[tuple[str, str]]:
    rows = chat.rows(
        "SELECT line_id, delivery_key FROM messages WHERE conversation_id = %s "
        "AND delivery_key LIKE '%%:nudge:%%' ORDER BY created_at, id"
    )
    return [(r[0], r[1]) for r in rows]


def transitions(chat: LoopChat) -> list[tuple[str, str, str]]:
    rows = chat.rows(
        "SELECT from_state, to_state, trigger FROM transitions WHERE conversation_id = %s ORDER BY id"
    )
    return [(r[0], r[1], r[2]) for r in rows]


# --- the exit check ------------------------------------------------------------------------------


def test_a_silent_applicant_is_stalled_then_nudged_inside_allowed_hours_then_abandoned(store):
    chat = LoopChat(store)
    assert chat.record.pending_since is not None  # the clock started when the question was asked

    silent_for(chat, 9 * MIN)
    assert sweep(chat) == [] and chat.record.state is State.IN_PROGRESS  # not yet

    silent_for(chat, 11 * MIN)
    assert [type(a).__name__ for _, a in sweep(chat)] == ["Stall"]
    assert chat.record.state is State.STALLED and nudges(chat) == []  # stalling sends nothing

    silent_for(chat, 5 * HOUR)
    ((_, first),) = sweep(chat)
    assert first.index == 1  # type: ignore[union-attr]
    assert chat.record.nudges_sent == 1 and [n[0] for n in nudges(chat)] == ["nudge_1"]

    assert sweep(chat) == []  # the same silence is not nudged twice
    assert chat.record.nudges_sent == 1

    silent_for(chat, 25 * HOUR)
    sweep(chat)
    assert [n[0] for n in nudges(chat)] == ["nudge_1", "nudge_2"]

    silent_for(chat, 73 * HOUR)
    sweep(chat)
    assert chat.record.state is State.ABANDONED and chat.record.outcome_reason is Reason.SILENCE
    assert chat.record.ended_at is not None and chat.record.pending_since is None
    assert transitions(chat)[-2:] == [
        ("in_progress", "stalled", "silence"),
        ("stalled", "abandoned", "silence"),
    ]
    assert sweep(chat) == []  # a finished conversation is left alone


def test_nudges_do_not_restart_the_clock(store):
    chat = LoopChat(store)
    silent_for(chat, 11 * MIN)
    sweep(chat)
    silent_for(chat, 5 * HOUR)
    before = chat.record.pending_since
    sweep(chat)  # sends the first nudge
    assert chat.record.pending_since == before  # abandonment is still measured from the question


def test_a_reply_after_abandonment_is_told_the_truth(store):
    chat = LoopChat(store)
    silent_for(chat, 11 * MIN)
    sweep(chat)
    silent_for(chat, 73 * HOUR)
    sweep(chat)
    result = chat.say("hola, perdón, sigo interesado", [], reply("x", "licence"))
    assert result.reply == ES["closed_for_silence"]
    assert "recruiter" not in (result.reply or "").lower()  # nobody is going to contact them
    assert result.state is State.ABANDONED


# --- a reply resumes the conversation ---------------------------------------------------------------


def test_a_reply_to_a_stalled_conversation_resumes_it_and_carries_on(store):
    chat = LoopChat(store)
    silent_for(chat, 5 * HOUR)
    sweep(chat)  # stalled
    sweep(chat)  # nudged
    assert chat.record.state is State.STALLED and chat.record.nudges_sent == 1

    result = chat.say(
        "perdona, sí tengo carnet",
        [save(Field.LICENCE, "sí tengo carnet", "yes")],
        reply("Genial. ¿Dónde vives?", "city"),
    )
    assert result.reply == "Genial. ¿Dónde vives?" and result.state is State.IN_PROGRESS
    assert chat.values() == {Field.LICENCE: True}
    assert chat.record.nudges_sent == 0  # a new silence starts from scratch
    assert ("stalled", "in_progress", "reply") in transitions(chat)


def test_a_stalled_applicant_whose_reply_disqualifies_them_is_not_an_error(store):
    chat = LoopChat(store)
    silent_for(chat, 15 * MIN)
    sweep(chat)
    assert chat.record.state is State.STALLED
    result = chat.say(
        "no tengo carnet", [save(Field.LICENCE, "no tengo carnet", "no")], reply("Vale.", None)
    )
    assert result.state is State.DISQUALIFIED and result.reply == ES["close_no_licence"]
    assert [t[:2] for t in transitions(chat)][-2:] == [
        ("stalled", "in_progress"),
        ("in_progress", "disqualified"),
    ]


def test_a_stalled_applicant_whose_reply_qualifies_them_is_not_an_error(store):
    from tests.behaviour.test_loop import ANSWERS, to_read_back

    chat = LoopChat(store)
    to_read_back(chat)
    assert chat.record.pending_field == "readback"
    silent_for(chat, 15 * MIN)
    sweep(chat)
    assert chat.record.state is State.STALLED
    result = chat.say(
        "sí, todo correcto", [("resolve_confirmation", {"answer": "yes"})], reply("Listo.", None)
    )
    assert result.state is State.QUALIFIED and ANSWERS  # the same turn that resumed it ended it


def test_coming_back_from_silence_keeps_the_count_of_messages_that_moved_nothing(store):
    from tests.behaviour.test_unexpected_input import ASK

    chat = LoopChat(store)
    for _ in range(2):
        chat.say("😀", [], ASK)
    silent_for(chat, 15 * MIN)
    sweep(chat)
    assert chat.record.state is State.STALLED
    chat.say("😀", [], ASK)  # the third in a row, not the first again
    assert chat.record.reask_counts["no_progress"] == 3


# --- quiet hours, consent, and the sweeper meeting a turn ------------------------------------------------


def test_a_due_nudge_waits_until_the_morning(store):
    chat = LoopChat(store)
    night = datetime(2026, 11, 24, 21, 0, tzinfo=UTC)  # 22:00 in Madrid
    silent_for(chat, 11 * MIN, night)
    sweep(chat, night)  # stalls (allowed at any hour)
    silent_for(chat, 5 * HOUR, night)
    assert sweep(chat, night) == [] and nudges(chat) == []  # due, but it is the middle of the night
    morning = datetime(2026, 11, 25, 7, 30, tzinfo=UTC)  # 08:30 in Madrid
    silent_for(chat, 5 * HOUR + (morning - night), morning)
    sweep(chat, morning)
    assert [n[0] for n in nudges(chat)] == ["nudge_1"]


def test_nothing_is_sent_to_someone_who_never_consented(store):
    from sazon_screening.core.turn import begin

    chat = LoopChat(store, consent="mmm", judge=["unclear"])  # still waiting for a clear yes
    assert chat.record.consented_at is None
    silent_for(chat, 11 * MIN)
    sweep(chat)
    silent_for(chat, 30 * HOUR)
    sweep(chat)
    assert chat.record.state is State.STALLED and nudges(chat) == []
    silent_for(chat, 73 * HOUR)
    sweep(chat)
    assert chat.record.state is State.ABANDONED
    assert begin  # (imported for symmetry with the opening, which starts the clock)


def test_a_conversation_with_a_turn_in_flight_is_left_alone(store):
    chat = LoopChat(store)
    silent_for(chat, 5 * HOUR)
    # An inbound message has arrived but its turn has not finished: the reply is about to go out.
    store.record_inbound(chat.id, "console", "in-flight-1", "ya estoy aquí")
    assert sweep(chat) == [] and chat.record.state is State.IN_PROGRESS


def test_a_retried_message_after_a_nudge_gets_its_own_reply_not_the_nudge(store):
    from sazon_screening.core.turn import handle_turn

    chat = LoopChat(store)
    silent_for(chat, 5 * HOUR)
    sweep(chat)
    sweep(chat)  # stalled, then nudged: an outbound message with no inbound
    first = chat.say(
        "sí tengo carnet",
        [save(Field.LICENCE, "sí tengo carnet", "yes")],
        reply("¿Dónde vives?", "city"),
    )
    # The same message delivered again (a provider retry) returns the stored reply to it.
    again = handle_turn(chat.deps, chat.id, "sí tengo carnet", f"{chat.id}-m{chat._n}")  # pyright: ignore[reportPrivateUsage]
    assert again.duplicate and again.reply == first.reply == "¿Dónde vives?"


def test_a_second_silence_gets_its_own_nudges(store):
    chat = LoopChat(store)
    silent_for(chat, 5 * HOUR)
    sweep(chat)
    sweep(chat)
    chat.say("sí", [save(Field.LICENCE, "sí", "yes")], reply("¿Dónde vives?", "city"))
    silent_for(
        chat, 6 * HOUR
    )  # a different moment: in real life the question is asked at another time
    sweep(chat)
    sweep(chat)
    keys = [n[1] for n in nudges(chat)]
    assert [n[0] for n in nudges(chat)] == ["nudge_1", "nudge_1"] and len(set(keys)) == 2


def test_the_opening_starts_the_clock_and_ending_the_conversation_stops_it(store):
    chat = LoopChat(store)
    assert chat.record.pending_since is not None
    chat.say(
        "no tengo carnet", [save(Field.LICENCE, "no tengo carnet", "no")], reply("Vale.", None)
    )
    assert chat.record.state is State.DISQUALIFIED and chat.record.pending_since is None


@pytest.mark.parametrize("language", ["es", "en"])
def test_the_nudge_is_in_the_applicants_language(store, language):
    chat = LoopChat(store, language=language, consent="sí" if language == "es" else "yes")
    silent_for(chat, 5 * HOUR)
    sweep(chat)
    sweep(chat)
    sent = chat.rows("SELECT body FROM messages WHERE conversation_id = %s AND line_id = 'nudge_1'")
    assert [r[0] for r in sent] == [LINES[language]["nudge_1"]]


# --- going quiet in the middle of a confirmation --------------------------------------------------


def test_going_quiet_while_a_confirmation_is_pending_loses_nothing(store):
    chat = LoopChat(store)
    chat.say("sí", [save(Field.LICENCE, "sí", "yes")], reply("¿Dónde vives?", "city"))
    first = chat.say("vivo en Lima", [save(Field.CITY, "Lima", "Lima")], reply("Ah.", "city"))
    assert first.reply == ES["confirm_out_of_area"].format(city="Lima")
    assert chat.record.pending_outcome == "out_of_area:Lima"

    silent_for(chat, 15 * MIN)
    sweep(chat)
    assert chat.record.state is State.STALLED
    assert chat.record.pending_outcome == "out_of_area:Lima"  # stalling kept the open question

    # They come back and answer it: the conversation picks up exactly where it was.
    chat.say("sí, ahí vivo", [("resolve_confirmation", {"answer": "yes"})], reply("Vale.", "name"))
    last = chat.say(
        "Ana López", [save(Field.NAME, "Ana López", "Ana López")], reply("Gracias.", None)
    )
    assert last.state is State.DISQUALIFIED and chat.record.outcome_reason is Reason.OUT_OF_AREA


def test_going_quiet_while_readings_wait_for_confirmation_loses_nothing(store):
    chat = LoopChat(store)
    chat.say("sí", [save(Field.LICENCE, "sí", "yes")], reply("¿Dónde vives?", "city"))
    chat.say(
        "madrid o barcelona, no sé",
        [save(Field.CITY, "madrid o barcelona", "Madrid", certainty="unsure")],
        reply("¿Madrid?", "confirm"),
    )
    held = chat.record.pending_outcome
    assert held and held.startswith("confirm_values:")
    silent_for(chat, 15 * MIN)
    sweep(chat)
    assert chat.record.state is State.STALLED and chat.record.pending_outcome == held
    chat.say(
        "sí, Madrid", [("resolve_confirmation", {"answer": "yes"})], reply("Vale.", "availability")
    )
    assert chat.values()[Field.CITY] == "Madrid" and chat.record.state is State.IN_PROGRESS


# --- a bare "yes" after a long silence is not a confirmation --------------------------------------
# Found with the real model: stalled at the read-back and nudged, an applicant who replied "sí" was
# qualified at once. They may have meant "I'm back", and had not looked at the summary again.


def _stalled_at_the_read_back(store):
    from tests.behaviour.test_loop import to_read_back

    chat = LoopChat(store)
    to_read_back(chat)
    assert chat.record.pending_field == "readback"
    silent_for(chat, 15 * MIN)
    sweep(chat)
    assert chat.record.state is State.STALLED
    return chat


@pytest.mark.parametrize("bare", ["sí", "vale", "ok", "claro"])
def test_a_bare_yes_after_a_silence_shows_the_read_back_again_instead_of_qualifying(store, bare):
    from sazon_screening.core.lines import readback

    chat = _stalled_at_the_read_back(store)
    result = chat.say(bare, [("resolve_confirmation", {"answer": "yes"})], reply("Perfecto.", None))
    assert result.state is State.IN_PROGRESS and chat.record.pending_field == "readback"
    assert result.reply == readback(chat.record.fields, "es", "es")  # the summary, in full, again
    # Now that they have seen it again, the next yes is a confirmation.
    done = chat.say("sí", [("resolve_confirmation", {"answer": "yes"})], reply("Listo.", None))
    assert done.state is State.QUALIFIED


def test_an_explicit_confirmation_after_a_silence_still_qualifies(store):
    chat = _stalled_at_the_read_back(store)
    done = chat.say(
        "sí, todo correcto", [("resolve_confirmation", {"answer": "yes"})], reply("Listo.", None)
    )
    assert done.state is State.QUALIFIED  # they said what they were agreeing to


def test_a_bare_yes_with_no_silence_is_a_confirmation_as_before(store):
    from tests.behaviour.test_loop import to_read_back

    chat = LoopChat(store)
    to_read_back(chat)
    done = chat.say("sí", [("resolve_confirmation", {"answer": "yes"})], reply("Listo.", None))
    assert done.state is State.QUALIFIED


def test_the_extra_caution_applies_only_to_the_turn_that_ended_the_silence(store):
    chat = _stalled_at_the_read_back(store)
    chat.say("sí", [("resolve_confirmation", {"answer": "yes"})], reply("x", None))  # shown again
    assert chat.record.state is State.IN_PROGRESS
    # They go quiet again and come back with a bare yes: shown again once more, not qualified.
    silent_for(chat, 15 * MIN)
    sweep(chat)
    again = chat.say("sí", [("resolve_confirmation", {"answer": "yes"})], reply("x", None))
    assert again.state is State.IN_PROGRESS
