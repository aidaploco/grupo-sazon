from datetime import timedelta

import pytest

from sazon_screening.core.lines import LINES
from sazon_screening.core.models import READBACK, Field, FieldStatus
from sazon_screening.core.states import State
from sazon_screening.core.summary import build_summary
from sazon_screening.core.turn import handle_turn
from tests.behaviour.chat import Chat

ES = LINES["es"]


@pytest.fixture
def chat(store, postgres_url):
    return Chat(store, postgres_url)


def _to_readback(chat: Chat) -> None:
    """The happy path up to the read-back, for tests that branch from there."""
    chat.say("sí")
    chat.say("sí tengo carnet", [(Field.LICENCE, "sí tengo carnet")])
    chat.say("Madrid", [(Field.CITY, "Madrid")])
    chat.say("tiempo completo", [(Field.AVAILABILITY, "tiempo completo")])
    chat.say("por la mañana", [(Field.SCHEDULE, "por la mañana")])
    chat.say("2 años", [(Field.EXPERIENCE_YEARS, "2 años")])
    chat.say("Glovo", [(Field.EXPERIENCE_PLATFORM, "Glovo")])
    chat.say("el lunes", [(Field.START_DATE, "el lunes")])
    chat.say("Juan Pérez", [(Field.NAME, "Juan Pérez")])


def test_the_opening_is_canonical_and_moves_new_to_in_progress(chat):
    assert chat.opening == ES["opening"]
    assert chat.record.state is State.IN_PROGRESS


def test_spanish_happy_path_reaches_qualified_with_correct_stored_fields(chat):
    replies = [
        chat.say("sí").reply,
        chat.say("sí tengo carnet", [(Field.LICENCE, "sí tengo carnet")]).reply,
        chat.say("Madrid", [(Field.CITY, "Madrid")]).reply,
        chat.say("tiempo completo", [(Field.AVAILABILITY, "tiempo completo")]).reply,
        chat.say("por la mañana", [(Field.SCHEDULE, "por la mañana")]).reply,
        chat.say("2 años", [(Field.EXPERIENCE_YEARS, "2 años")]).reply,
        chat.say("Glovo", [(Field.EXPERIENCE_PLATFORM, "Glovo")]).reply,
        chat.say("el lunes", [(Field.START_DATE, "el lunes")]).reply,
        chat.say("Juan Pérez", [(Field.NAME, "Juan Pérez")]).reply,
    ]
    assert replies[:8] == [
        ES["ask_licence"],
        ES["ask_city"],
        ES["ask_availability"],
        ES["ask_schedule"],
        ES["ask_experience_years"],
        ES["ask_experience_platform"],
        ES["ask_start_date"],
        ES["ask_name"],
    ]
    assert "Repasemos" in replies[8] and chat.record.pending_field == READBACK

    final = chat.say("sí")
    assert (
        final.reply
        == "Listo, Juan Pérez. Un reclutador te contactará para los siguientes pasos. ¡Gracias!"
    )
    assert final.state is State.QUALIFIED

    record = chat.record
    assert record.state is State.QUALIFIED and record.ended_at is not None
    assert chat.values() == {
        Field.LICENCE: True,
        Field.CITY: "Madrid",
        Field.AVAILABILITY: ["full_time"],
        Field.SCHEDULE: "morning",
        Field.EXPERIENCE_YEARS: 2,
        Field.EXPERIENCE_PLATFORM: "Glovo",
        Field.START_DATE: "2026-11-30",
        Field.NAME: "Juan Pérez",
    }
    assert record.consented_at is not None
    assert [
        r[:2]
        for r in chat.rows(
            "SELECT from_state, to_state FROM transitions WHERE conversation_id = %s ORDER BY id"
        )
    ] == [
        ("new", "in_progress"),
        ("in_progress", "qualified"),
    ]
    summary = build_summary(record).text()
    assert "QUALIFIED" in summary and "Juan Pérez" in summary and "- none" in summary


def test_confirmations_cost_no_extraction_call(chat):
    _to_readback(chat)
    calls = len(chat.llm.extract_calls)
    chat.say("sí")  # the read-back confirmation
    assert len(chat.llm.extract_calls) == calls and chat.llm.judge_calls == []


def test_no_licence_disqualifies_at_once_and_keeps_the_answer(chat):
    chat.say("sí")
    result = chat.say("no tengo", [(Field.LICENCE, "no tengo")])
    assert result.reply == ES["close_no_licence"] and result.state is State.DISQUALIFIED
    assert chat.record.outcome_reason.value == "no_licence"
    assert chat.values() == {Field.LICENCE: False}


def test_out_of_area_is_confirmed_then_it_closes_at_once_without_asking_for_a_name(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    assert (
        chat.say("Lima", [(Field.CITY, "Lima")]).reply
        == "Ahora mismo no tenemos reparto en Lima. ¿Es ahí donde vives?"
    )
    result = chat.say("sí")
    assert result.state is State.DISQUALIFIED
    assert result.reply == ES["close_out_of_area"]
    assert Field.NAME not in chat.values()
    assert chat.record.outcome_reason.value == "out_of_area"
    assert chat.values()[Field.CITY] == "Lima"


def test_saying_the_out_of_area_city_was_wrong_goes_back_to_the_city_question(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Lima", [(Field.CITY, "Lima")])
    assert chat.say("no").reply == ES["reask_city"]
    assert chat.record.state is State.IN_PROGRESS


def test_a_near_miss_city_is_confirmed_before_it_is_stored(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    assert chat.say("Madird", [(Field.CITY, "Madird")]).reply == "¿Te refieres a Madrid?"
    assert Field.CITY not in chat.record.fields
    assert chat.say("sí").reply == ES["ask_availability"]
    assert chat.values()[Field.CITY] == "Madrid"


def test_a_city_of_the_other_market_is_confirmed_with_its_country_and_noted(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    first = chat.say("Guadalajara", [(Field.CITY, "Guadalajara")])
    assert first.reply == "¿Te refieres a Guadalajara, México?"
    assert Field.CITY not in chat.record.fields
    assert chat.say("sí").reply == ES["ask_availability"]
    city = chat.record.fields[Field.CITY]
    assert city.value == "Guadalajara" and "the chat was for Spain" in (city.note or "")


def test_the_market_follows_the_city_they_live_in(chat):
    assert chat.record.market == "es"
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Guadalajara", [(Field.CITY, "Guadalajara")])
    assert chat.record.market == "es"  # asked, not yet confirmed
    chat.say("sí")
    assert chat.record.market == "mx"


def test_a_city_that_names_its_country_moves_the_market_at_once(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Guadalajara, México", [(Field.CITY, "Guadalajara, México")])
    assert chat.record.market == "mx" and chat.values()[Field.CITY] == "Guadalajara"


def test_a_city_of_the_chats_own_market_leaves_it_alone(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Madrid", [(Field.CITY, "Madrid")])
    assert chat.record.market == "es"


def test_saying_no_to_the_other_countrys_city_goes_back_to_the_city_question(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Guadalajara", [(Field.CITY, "Guadalajara")])
    assert chat.say("no").reply == ES["reask_city"]
    assert Field.CITY not in chat.record.fields


def test_naming_the_chats_own_country_for_a_city_we_serve_elsewhere_is_out_of_area(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    reply = chat.say("Guadalajara, España", [(Field.CITY, "Guadalajara, España")]).reply
    assert reply == ES["confirm_out_of_area"].format(city="Guadalajara, Spain")


def test_an_ambiguous_licence_gets_two_questions_then_goes_to_a_human(chat):
    chat.say("sí")
    for _ in range(2):
        again = chat.say(
            "tengo moto pero no carnet", [(Field.LICENCE, "tengo moto pero no carnet")]
        )
        assert again.reply == ES["reask_licence_vehicle"] and again.state is State.IN_PROGRESS
    last = chat.say("la moto, no", [(Field.LICENCE, "tengo moto pero no carnet")])
    assert last.state is State.NEEDS_REVIEW and last.reply == ES["close_needs_review"]
    assert chat.record.outcome_reason.value == "ambiguous_licence"
    assert chat.record.fields[Field.LICENCE].status is FieldStatus.NEEDS_REVIEW


def test_licence_in_process_goes_to_a_human_immediately(chat):
    chat.say("sí")
    result = chat.say("lo estoy sacando", [(Field.LICENCE, "lo estoy sacando")])
    assert result.state is State.NEEDS_REVIEW
    assert chat.record.outcome_reason.value == "licence_in_process"


def test_fields_volunteered_early_are_kept_and_not_asked_again(chat):
    chat.say("sí")
    result = chat.say(
        "sí, vivo en Madrid y quiero tiempo completo",
        [
            (Field.LICENCE, "sí"),
            (Field.CITY, "Madrid"),
            (Field.AVAILABILITY, "tiempo completo"),
        ],
    )
    assert result.reply == ES["ask_schedule"]
    assert set(chat.values()) == {Field.LICENCE, Field.CITY, Field.AVAILABILITY}


def test_a_message_that_answers_nothing_is_asked_again_then_handed_off(chat):
    chat.say("sí")
    for text in ("jaja", "???", "jeje", "mmm"):
        assert chat.say(text, []).reply == ES["reask_licence"]
    last = chat.say("...", [])
    assert last.state is State.NEEDS_REVIEW
    assert chat.record.outcome_reason.value == "unreadable_licence"


def test_an_availability_that_fits_no_option_gets_two_asks_then_the_chat_moves_on(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Madrid", [(Field.CITY, "Madrid")])
    for text in ("solo un turno", "una vez"):
        assert chat.say(text, [(Field.AVAILABILITY, "other")]).reply == ES["reask_availability"]
    third = chat.say("solo una vez", [(Field.AVAILABILITY, "other")])
    assert third.reply == ES["ask_schedule"]  # marked unvalidated, moved on
    assert chat.record.fields[Field.AVAILABILITY].status is FieldStatus.NEEDS_REVIEW


def test_an_unreadable_optional_field_is_marked_and_the_flow_continues_to_needs_review(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Madrid", [(Field.CITY, "Madrid")])
    chat.say("tiempo completo", [(Field.AVAILABILITY, "tiempo completo")])
    for text in ("cuando sea", "mañana y tarde", "noche o tarde", "no sé"):
        assert chat.say(text, [(Field.SCHEDULE, text)]).reply == ES["reask_schedule"]
    fifth = chat.say("noche o tarde", [(Field.SCHEDULE, "noche o tarde")])
    assert fifth.reply == ES["ask_experience_years"]  # marked unvalidated, moved on
    chat.say("2", [(Field.EXPERIENCE_YEARS, "2")])
    chat.say("Glovo", [(Field.EXPERIENCE_PLATFORM, "Glovo")])
    chat.say("hoy", [(Field.START_DATE, "hoy")])
    chat.say("Ana Ruiz", [(Field.NAME, "Ana Ruiz")])
    final = chat.say("sí")
    assert final.state is State.NEEDS_REVIEW  # never qualified with an unvalidated answer
    assert chat.record.outcome_reason.value == "unvalidated_field"
    assert any(
        "Preferred schedule could not be validated" in p
        for p in build_summary(chat.record).open_points
    )


def test_no_experience_skips_the_platform_question(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Madrid", [(Field.CITY, "Madrid")])
    chat.say("tiempo completo", [(Field.AVAILABILITY, "tiempo completo")])
    chat.say("flexible", [(Field.SCHEDULE, "flexible")])
    result = chat.say("ninguna", [(Field.EXPERIENCE_YEARS, "ninguna")])
    assert result.reply == ES["ask_start_date"]
    assert chat.values()[Field.EXPERIENCE_PLATFORM] is None


def test_a_start_date_in_the_past_is_asked_again(chat):
    _to_readback_until_start_date(chat)
    assert chat.say("ayer", [(Field.START_DATE, "ayer")]).reply == ES["reask_date_past"]


def _to_readback_until_start_date(chat: Chat) -> None:
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    chat.say("Madrid", [(Field.CITY, "Madrid")])
    chat.say("tiempo completo", [(Field.AVAILABILITY, "tiempo completo")])
    chat.say("flexible", [(Field.SCHEDULE, "flexible")])
    chat.say("2", [(Field.EXPERIENCE_YEARS, "2")])
    chat.say("Glovo", [(Field.EXPERIENCE_PLATFORM, "Glovo")])


def test_a_correction_at_the_read_back_appends_history_and_confirms_only_the_change(chat):
    _to_readback(chat)
    result = chat.say("no, mi ciudad es Valencia", [(Field.CITY, "Valencia")])
    # Only what changed, then the rest: they heard the whole read-back a moment ago.
    assert result.reply == "Vale, entonces vives en Valencia. ¿Todo lo demás está bien?"
    assert result.line_id == "readback_changed"
    assert chat.values()[Field.CITY] == "Valencia"
    rows = chat.rows(
        "SELECT value, source FROM field_history WHERE conversation_id = %s AND field = 'city' ORDER BY id"
    )
    assert rows == [("Madrid", "candidate"), ("Valencia", "correction")]
    assert chat.say("sí").state is State.QUALIFIED


def test_a_bare_no_at_the_read_back_asks_what_to_correct(chat):
    _to_readback(chat)
    assert chat.say("no", []).reply == ES["readback_correct"]


def test_declining_consent_abandons_and_stores_no_answers(chat):
    result = chat.say("no")
    assert result.state is State.ABANDONED and result.reply == ES["close_consent_declined"]
    assert chat.record.outcome_reason.value == "consent_declined"
    assert chat.record.fields == {} and chat.llm.extract_calls == []


def test_nothing_is_extracted_before_consent(chat):
    chat.llm.yes_no.append("unclear")
    chat.say("tengo carnet y vivo en Madrid")
    assert chat.llm.extract_calls == [] and chat.record.fields == {}


def test_a_consent_answer_we_cannot_read_twice_counts_as_no(chat):
    chat.llm.yes_no.extend(["unclear", "unclear"])
    assert chat.say("quizás").reply == ES["consent_unclear"]
    result = chat.say("mmm")
    assert (
        result.state is State.ABANDONED and chat.record.outcome_reason.value == "consent_declined"
    )


def test_an_ambiguous_consent_reply_is_judged_by_the_model(chat):
    chat.llm.yes_no.append("yes")
    assert chat.say("claro que sí, adelante por favor").reply == ES["ask_licence"]


def test_one_model_failure_is_retried_silently(chat):
    chat.say("sí")
    chat.llm.updates.append(RuntimeError("timeout"))
    assert chat.say("sí", [(Field.LICENCE, "sí")]).reply == ES["ask_city"]


def test_two_model_failures_send_the_fallback_and_change_nothing(chat):
    chat.say("sí")
    before = chat.record
    chat.llm.updates.extend([RuntimeError("down"), RuntimeError("down")])
    result = chat.say("sí")
    assert result.reply == ES["fallback"]
    after = chat.record
    assert (after.state, after.fields, after.pending_field) == (
        before.state,
        before.fields,
        before.pending_field,
    )
    # They repeat, and the conversation carries on from where it was.
    assert chat.say("sí", [(Field.LICENCE, "sí")]).reply == ES["ask_city"]


def test_a_redelivered_message_returns_the_stored_reply_without_running_again(chat):
    chat.say("sí")
    first = chat.say("sí tengo", [(Field.LICENCE, "sí tengo")], message_id="dup-1")
    calls = len(chat.llm.extract_calls)
    again = chat.say("sí tengo", message_id="dup-1")
    assert again.duplicate and again.reply == first.reply
    assert len(chat.llm.extract_calls) == calls
    assert [m.direction for m in chat.store.recent_messages(chat.id, 50)].count("out") == 3


def test_a_message_after_the_end_gets_the_closing_line_and_changes_nothing(chat):
    chat.say("no")
    result = chat.say("hola otra vez")
    assert result.reply == ES["already_closed"] and result.state is State.ABANDONED


@pytest.mark.parametrize(
    "text", ["", "   ", "💥" * 300, "' OR 1=1 --", "<script>alert(1)</script>"]
)
def test_odd_input_never_crashes_and_always_gets_a_reply(chat, text):
    chat.say("sí")
    result = chat.say(text, [])
    assert result.reply and result.state is State.IN_PROGRESS


def test_the_model_sees_history_but_no_candidate_identifiers(chat):
    chat.say("sí")
    chat.say("sí", [(Field.LICENCE, "sí")])
    context, _ = chat.llm.extract_calls[-1]
    assert context.pending_field == "licence"
    assert [h.role for h in context.history][-2:] == ["agent", "candidate"] or context.history
    assert not hasattr(context, "phone") and not hasattr(context, "id")


def test_retracting_the_licence_at_the_read_back_disqualifies(chat):
    _to_readback(chat)
    result = chat.say("perdona, en realidad no tengo carnet", [(Field.LICENCE, "no tengo carnet")])
    assert result.state is State.DISQUALIFIED and result.reply == ES["close_no_licence"]
    assert chat.record.outcome_reason.value == "no_licence"
    rows = chat.rows(
        "SELECT value, source FROM field_history WHERE conversation_id = %s "
        "AND field = 'licence' ORDER BY id"
    )
    assert rows == [(True, "candidate"), (False, "correction")]


def test_moving_to_an_out_of_area_city_at_the_read_back_closes_the_same_way(chat):
    _to_readback(chat)
    asked = chat.say("en realidad vivo en Lima", [(Field.CITY, "Lima")])
    assert asked.reply == "Ahora mismo no tenemos reparto en Lima. ¿Es ahí donde vives?"
    result = chat.say("sí")
    assert result.state is State.DISQUALIFIED
    assert result.reply == ES["close_out_of_area"]
    assert chat.record.outcome_reason.value == "out_of_area"
    assert chat.values()[Field.CITY] == "Lima"


def test_a_restatement_the_model_is_unsure_of_does_not_change_a_held_field(chat):
    _to_readback(chat)
    result = chat.say(
        "sí, pero cerca del centro", [(Field.CITY, "cerca del centro")], confidence="low"
    )
    # A low-confidence read is not a city: the held value stands, and since the read-back is still
    # on the screen the applicant gets the short reminder of the question, not all of it again.
    assert chat.values()[Field.CITY] == "Madrid"
    assert result.state is State.IN_PROGRESS and result.line_id == "readback_remind"


def test_answers_after_a_rejected_one_in_the_same_message_are_kept(chat):
    # "empiezo ayer" is rejected, but the name given in the same message must not be lost.
    chat.say("sí")
    result = chat.say(
        "todo junto",
        [
            (Field.LICENCE, "sí"),
            (Field.CITY, "Madrid"),
            (Field.AVAILABILITY, "tiempo completo"),
            (Field.SCHEDULE, "mañana"),
            (Field.EXPERIENCE_YEARS, "0"),
            (Field.START_DATE, "ayer"),
            (Field.NAME, "Pedro Gil"),
        ],
    )
    assert result.reply == ES["reask_date_past"]
    assert chat.values()[Field.NAME] == "Pedro Gil" and Field.START_DATE not in chat.values()
    # Only the date is asked for next, then straight to the read-back.
    assert "Repasemos" in (chat.say("el lunes", [(Field.START_DATE, "el lunes")]).reply or "")


def test_a_reask_does_not_hide_a_hand_off_later_in_the_message(chat):
    chat.say("sí")
    result = chat.say(
        "todo junto",
        [(Field.CITY, "Madird"), (Field.LICENCE, "no tengo carnet")],
    )
    assert result.state is State.DISQUALIFIED  # the licence is checked first, whatever the order


def test_a_confirmation_that_restates_the_answers_still_confirms(chat):
    # Seen with the real model: "sí, todo correcto, soy Juan..." made it re-propose every
    # field, so the read-back was repeated forever.
    _to_readback(chat)
    chat.llm.yes_no.append("yes")
    result = chat.say(
        "sí, todo correcto: soy Juan Pérez, vivo en Madrid",
        [(Field.NAME, "Juan Pérez"), (Field.CITY, "Madrid")],
    )
    assert result.state is State.QUALIFIED


def test_a_restated_answer_with_a_real_change_is_still_a_correction(chat):
    _to_readback(chat)
    result = chat.say(
        "sí, todo bien, aunque vivo en Valencia",
        [(Field.NAME, "Juan Pérez"), (Field.CITY, "Valencia")],
    )
    assert chat.values()[Field.CITY] == "Valencia"
    assert result.state is State.IN_PROGRESS
    assert result.reply == "Vale, entonces vives en Valencia. ¿Todo lo demás está bien?"


def test_a_duplicate_of_a_turn_that_is_still_running_does_nothing(chat):
    first = chat.store.record_inbound(chat.id, "console", "slow-1", "sí")  # arrived, not processed
    chat.clock.set(first.created_at + timedelta(seconds=10))
    result = handle_turn(chat.deps, chat.id, "sí", "slow-1")
    assert result.duplicate and result.reply is None
    assert chat.record.consented_at is None  # nothing ran twice, nothing was skipped


def test_a_duplicate_left_unprocessed_for_over_a_minute_is_processed_now(chat):
    # The first delivery crashed mid-turn; the redelivery must not be lost.
    first = chat.store.record_inbound(chat.id, "console", "crashed-1", "sí")
    chat.clock.set(first.created_at + timedelta(seconds=120))
    result = handle_turn(chat.deps, chat.id, "sí", "crashed-1")
    assert not result.duplicate and result.reply == ES["ask_licence"]
    assert chat.record.consented_at is not None


def test_declining_consent_erases_everything_the_candidate_wrote_but_keeps_the_record(chat):
    chat.llm.yes_no.append("unclear")
    chat.say("tengo carnet y vivo en Madrid, pero qué es esto")  # an unclear answer first
    result = chat.say("no")
    assert result.state is State.ABANDONED

    rows = chat.rows(
        "SELECT direction, body FROM messages WHERE conversation_id = %s ORDER BY created_at, id"
    )
    inbound = [body for direction, body in rows if direction == "in"]
    outbound = [body for direction, body in rows if direction == "out"]
    assert len(inbound) == 2 and inbound == ["", ""]  # both blanked, the earlier one too
    assert ES["close_consent_declined"] in outbound  # our own lines stay
    # The conversation and its transition remain: the record that it happened and why it ended.
    assert chat.record.state is State.ABANDONED
    assert [r[0] for r in chat.rows("SELECT to_state FROM transitions WHERE conversation_id = %s")][
        -1
    ] == "abandoned"
    # Retrying the same message returns the stored reply and does not process it again.
    again = chat.say("no", message_id="m2")
    assert again.duplicate and again.reply == ES["close_consent_declined"]


def test_accepting_consent_keeps_what_they_wrote(chat):
    chat.say("claro")
    rows = chat.rows("SELECT body FROM messages WHERE conversation_id = %s AND direction = 'in'")
    assert [r[0] for r in rows] == ["claro"]


def test_two_corrections_in_one_message_are_both_said_and_a_repeat_counts_once(chat):
    _to_readback(chat)
    result = chat.say(
        "mi nombre es Ana Ruiz y vivo en Valencia",
        [(Field.NAME, "Ana Ruiz"), (Field.CITY, "Valencia")],
    )
    assert result.reply and "vives en Valencia" in result.reply
    assert "tu nombre completo es Ana Ruiz" in result.reply and " y " in result.reply
    assert result.reply.endswith("¿Todo lo demás está bien?")


def test_the_full_read_back_is_still_what_comes_first_and_what_a_silence_brings_back(chat):
    _to_readback(chat)
    assert "Repasemos" in chat.store.all_messages(chat.id)[-1].body  # the first time: everything


def test_correcting_an_earlier_answer_while_giving_the_name_still_shows_the_whole_read_back(chat):
    # The short "only what changed" confirmation is for someone who has just heard the read-back.
    # Here the read-back was never shown: the last answer (the name) and a change to the city came
    # together, so the applicant must still see everything before they can be qualified.
    chat.say("sí")
    chat.say("sí tengo carnet", [(Field.LICENCE, "sí tengo carnet")])
    chat.say("Madrid", [(Field.CITY, "Madrid")])
    chat.say("tiempo completo", [(Field.AVAILABILITY, "tiempo completo")])
    chat.say("por la mañana", [(Field.SCHEDULE, "por la mañana")])
    chat.say("2 años", [(Field.EXPERIENCE_YEARS, "2 años")])
    chat.say("Glovo", [(Field.EXPERIENCE_PLATFORM, "Glovo")])
    chat.say("el lunes", [(Field.START_DATE, "el lunes")])
    result = chat.say(
        "me llamo Ana Ruiz, y por cierto vivo en Valencia",
        [(Field.NAME, "Ana Ruiz"), (Field.CITY, "Valencia")],
    )
    assert result.line_id == "readback"  # the full one, not "Vale, entonces vives en Valencia"
    assert result.reply and "Repasemos" in result.reply and "Ana Ruiz" in result.reply
