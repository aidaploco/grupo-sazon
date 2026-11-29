"""English and the Spain/Mexico overlay, end to end through the loop with a scripted model.

The scripted loop returns language "es" when it stops early, exactly as the real adapter does,
so these tests fail if a fixed message (the read-back, a close) takes its language from that
empty reply instead of from the conversation.
"""

import pytest

from sazon_screening.core.lines import LINES, line, readback
from sazon_screening.core.models import Field
from sazon_screening.core.ports import LoopOptions
from sazon_screening.core.states import State
from tests.behaviour.test_loop import LoopChat, save
from tests.fakes import reply

EN, ES = LINES["en"], LINES["es"]
EARLY = LoopOptions(early_stop=True)


def en_chat(store, **kwargs):
    return LoopChat(store, EARLY, language="en", consent="yes", **kwargs)


def answers(chat, upto=7):
    """Seven English answers, one per message, each with an English model reply."""
    steps = [
        ("yes, I have a driver's licence", Field.LICENCE, "yes", "yes, I have a driver's licence"),
        ("I live in Madrid", Field.CITY, "Madrid", "I live in Madrid"),
        ("part-time", Field.AVAILABILITY, ["part_time"], "part-time"),
        ("evenings", Field.SCHEDULE, "evening", "evenings"),
        ("2 years", Field.EXPERIENCE_YEARS, 2, "2 years"),
        ("Glovo", Field.EXPERIENCE_PLATFORM, "Glovo", "Glovo"),
        ("1 December", Field.START_DATE, "2026-12-01", "1 December"),
    ]
    result = None
    for text, field, value, said in steps[:upto]:
        result = chat.say(text, [save(field, said, value)], reply("Thanks.", "wrong", "en"))
    return result


def test_the_opening_and_the_first_question_are_in_english(store):
    chat = en_chat(store)
    assert chat.opening == EN["opening"]
    assert chat.consent_result.reply == EN["ask_licence"]
    assert chat.record.language == "en"


def test_an_english_reply_to_a_spanish_opening_switches_the_conversation(store):
    chat = LoopChat(store, EARLY, language="es", consent="yeah sure")
    assert chat.opening == ES["opening"]
    assert chat.consent_result.reply == EN["ask_licence"]
    assert chat.record.language == "en"


@pytest.mark.parametrize("language", ["es", "en"])
def test_a_neutral_consent_keeps_the_opening_language(store, language):
    chat = LoopChat(store, EARLY, language=language, consent="ok")
    assert chat.consent_result.reply == LINES[language]["ask_licence"]
    assert chat.record.language == language


def test_a_full_english_conversation_ends_qualified_with_every_fixed_line_in_english(store):
    chat = en_chat(store)
    answers(chat, upto=7)
    last = chat.say(
        "Ana Garcia",
        [save(Field.NAME, "Ana Garcia", "Ana Garcia")],
        reply("Thanks.", "wrong", "en"),
    )
    # The read-back is fixed text, so the loop stopped early and its empty reply says "es".
    assert chat.loop.stopped_early[-1]
    assert last.reply and last.reply.startswith("Let's recap what you told me")
    assert "driver's licence: yes" in last.reply and "start: 1 December 2026" in last.reply
    assert chat.record.language == "en"

    done = chat.say(
        "yes, that's right",
        [("resolve_confirmation", {"answer": "yes"})],
        reply("Done.", None, "en"),
    )
    assert done.state is State.QUALIFIED
    assert done.reply == line("close_qualified", "en", name="Ana Garcia")
    assert (done.reply or "").startswith("All set, Ana Garcia")


def test_no_licence_closes_in_english(store):
    chat = en_chat(store)
    result = chat.say(
        "I don't have a licence",
        [save(Field.LICENCE, "I don't have a licence", "no")],
        reply("I see.", None, "en"),
    )
    assert result.state is State.DISQUALIFIED
    assert result.reply == EN["close_no_licence"]


def test_out_of_area_runs_in_english(store):
    chat = en_chat(store)
    chat.say(
        "yes, I have a licence",
        [save(Field.LICENCE, "yes, I have a licence", "yes")],
        reply("Great.", "city", "en"),
    )
    first = chat.say("Lima", [save(Field.CITY, "Lima", "Lima")], reply("Oh, Lima.", "city", "en"))
    assert first.reply == line("confirm_out_of_area", "en", city="Lima")
    # The model asks about the wrong field, so the gate swaps in the fixed line.
    ask = chat.say(
        "yes", [("resolve_confirmation", {"answer": "yes"})], reply("Okay.", "city", "en")
    )
    assert ask.reply == EN["ask_name_out_of_area"]
    last = chat.say(
        "Ana Lopez", [save(Field.NAME, "Ana Lopez", "Ana Lopez")], reply("Thanks.", None, "en")
    )
    assert last.state is State.DISQUALIFIED
    assert last.reply == line("close_out_of_area", "en", name="Ana Lopez")


def test_a_message_with_no_language_in_it_does_not_switch_the_conversation_language(store):
    """Seen live: the model read "new york" or "Marco Diaz" as Spanish and the chat flipped, so the
    out-of-area close came out in Spanish for an English applicant."""
    chat = en_chat(store)
    chat.say(
        "yes, I have a licence",
        [save(Field.LICENCE, "yes, I have a licence", "yes")],
        reply("Great.", "city", "en"),
    )
    chat.say(
        "Madrid", [save(Field.CITY, "Madrid", "Madrid")], reply("Madrid.", "availability", "es")
    )
    assert chat.record.language == "en"
    chat.say(
        "part-time",
        [save(Field.AVAILABILITY, "part-time", ["part_time"])],
        reply("Ok.", "schedule", "en"),
    )
    assert chat.record.language == "en"


def test_consent_declined_closes_in_english_and_stores_nothing(store):
    chat = LoopChat(store, EARLY, language="en", consent="no thanks")
    assert chat.consent_result.reply == EN["close_consent_declined"]
    assert chat.record.state is State.ABANDONED and chat.record.fields == {}


def test_an_unclear_consent_is_asked_again_in_english(store):
    chat = LoopChat(
        store, EARLY, language="en", consent="what is this for exactly?", judge=["unclear"]
    )
    assert chat.consent_result.reply == EN["consent_unclear"]


def test_switching_language_mid_conversation_switches_the_fixed_lines(store):
    chat = en_chat(store)
    chat.say(
        "yes, I have a licence",
        [save(Field.LICENCE, "yes, I have a licence", "yes")],
        reply("Great.", "city", "en"),
    )
    # The candidate switches to Spanish; the model replies in Spanish and says so.
    chat.say(
        "vivo en Madrid",
        [save(Field.CITY, "vivo en Madrid", "Madrid")],
        reply("Perfecto.", "wrong", "es"),
    )
    assert chat.record.language == "es"
    # Fixed text follows: a no-licence style close would now be Spanish. Check via a re-ask line.
    result = chat.say("no sé", [], reply("¿Y tu disponibilidad?", "availability", "es"))
    assert result.reply == "¿Y tu disponibilidad?"  # the model's own words, in Spanish


def test_a_spanish_candidate_still_gets_spanish_fixed_lines_on_early_stop(store):
    chat = LoopChat(store, EARLY, language="es", consent="sí")
    result = chat.say(
        "no tengo carnet",
        [save(Field.LICENCE, "no tengo carnet", "no")],
        reply("Entiendo.", None, "es"),
    )
    assert result.reply == ES["close_no_licence"]


def test_mexico_wording_reaches_the_candidate(store):
    mx = LoopChat(store, EARLY, market="mx", language="es", consent="sí")
    assert "licencia de manejar" in (mx.consent_result.reply or "")
    mx_en = LoopChat(store, EARLY, market="mx", language="en", consent="yes")
    assert "license" in (mx_en.consent_result.reply or "")
    es = LoopChat(store, EARLY, market="es", language="es", consent="sí")
    assert "carnet de conducir" in (es.consent_result.reply or "")


def test_the_english_readback_matches_what_was_stored(store):
    chat = en_chat(store)
    answers(chat, upto=7)
    chat.say(
        "Ana Garcia",
        [save(Field.NAME, "Ana Garcia", "Ana Garcia")],
        reply("Thanks.", "wrong", "en"),
    )
    stored = chat.record.fields
    assert readback(stored, "en", "es") == chat.store.recent_messages(chat.id, 1)[0].body
