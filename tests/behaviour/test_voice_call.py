"""One call without audio: `Call` runs the same turns as the chat, once per heard sentence."""

from sazon_screening.core.lines import LINES
from sazon_screening.core.models import Field
from sazon_screening.voice.call import Call, SilenceWatch, unhandled_text
from tests.behaviour.chat import Chat
from tests.fakes import update

ES = LINES["es"]


def new_call(store, postgres_url):
    chat = Chat(store, postgres_url)
    return chat, Call(chat.deps, chat.store, chat.id)


def test_the_call_opens_with_what_the_chat_already_said(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    assert call.opening() == chat.opening and not call.finished()


def test_a_heard_sentence_is_one_turn_and_the_reply_is_what_the_chat_would_say(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    heard = call.hear("sí")
    assert heard.text == ES["ask_licence"] and not heard.done
    assert call.opening() == ES["ask_licence"]  # a reconnect picks up at the last question


def test_silence_is_not_a_turn(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    assert call.hear("   ").text is None
    assert [m.direction for m in store.all_messages(chat.id)] == ["out"]


def test_the_turn_key_comes_from_the_database_so_a_new_worker_carries_on(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    call.hear("sí")
    chat.llm.updates.append(update((Field.LICENCE, "sí tengo carnet")))
    again = Call(chat.deps, chat.store, chat.id)  # a restarted worker: no memory of the count
    heard = again.hear("sí tengo carnet")
    assert heard.text == ES["ask_city"]  # a collided key would have replayed the old reply


def test_a_closing_ends_the_call_and_carries_the_line_id(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    heard = call.hear("no")  # consent declined
    assert heard.done and heard.text and call.finished()
    assert heard.line_id is not None


def test_the_read_back_is_spoken_as_sentences_while_the_page_keeps_the_written_one(
    store, postgres_url
):
    chat, call = new_call(store, postgres_url)
    call.hear("sí")
    spoken = None
    for field, said in (
        (Field.LICENCE, "sí tengo carnet"),
        (Field.CITY, "Madrid"),
        (Field.AVAILABILITY, "tiempo completo"),
        (Field.SCHEDULE, "por la mañana"),
        (Field.EXPERIENCE_YEARS, "2 años"),
        (Field.EXPERIENCE_PLATFORM, "Glovo"),
        (Field.START_DATE, "el lunes"),
        (Field.NAME, "Juan Pérez"),
    ):
        chat.llm.updates.append(update((field, said)))
        spoken = call.hear(said)
    assert spoken is not None and spoken.line_id == "readback" and not spoken.done
    assert spoken.text and spoken.text.startswith("A ver si lo tengo todo bien.")
    assert "Juan Pérez" in spoken.text and "Glovo" in spoken.text and ";" not in spoken.text
    written = [m.body for m in store.all_messages(chat.id) if m.direction == "out"][-1]
    assert "Repasemos" in written  # what the page shows is unchanged


def test_quiet_gets_one_question_and_then_a_goodbye():
    watch = SilenceWatch()
    assert [watch.quiet(), watch.quiet()] == ["ask", "hang_up"]


def test_speaking_again_starts_the_silence_over():
    watch = SilenceWatch()
    assert watch.quiet() == "ask"
    watch.spoke()
    assert watch.quiet() == "ask"  # not one step from a hang-up


def test_a_stray_english_word_does_not_turn_a_spanish_call_into_english(store, postgres_url):
    from dataclasses import replace

    chat = Chat(store, postgres_url)
    call = Call(replace(chat.deps, keep_language=True), chat.store, chat.id)
    call.hear("sí")
    chat.llm.updates.append(update(language="en"))  # the model reads "Hello?" as English
    heard = call.hear("Hello?")
    assert heard.text == ES["reask_licence"]  # still Spanish: the voice cannot speak English well
    assert chat.record.language == "es"


def test_without_the_pin_the_same_word_does_flip_the_language(store, postgres_url):
    chat = Chat(store, postgres_url)
    call = Call(chat.deps, chat.store, chat.id)
    call.hear("sí")
    chat.llm.updates.append(update(language="en"))
    assert (
        call.hear("Hello?").text != ES["reask_licence"]
    )  # the text chat keeps following the words


def test_recognition_is_told_the_words_that_matter():
    from sazon_screening.voice.terms import KEYTERMS

    for word in ("Guadalajara", "Monterrey", "Madrid", "CDMX", "Glovo", "Uber Eats", "Rappi"):
        assert word in KEYTERMS
    assert len(KEYTERMS) <= 100  # Deepgram's limit


def test_a_call_picked_up_again_opens_with_the_last_question_not_with_a_call_line(
    store, postgres_url
):
    chat, call = new_call(store, postgres_url)
    call.hear("sí")  # the licence question is now the last thing the application said
    call.record_spoken("¿Sigues ahí?", "still_there", "es")
    call.record_spoken("No te oigo, así que termino la llamada aquí.", "silent_goodbye", "es")
    assert call.opening() == ES["ask_licence"]


def test_a_call_picked_up_at_the_read_back_hears_it_as_sentences(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    call.hear("sí")
    for field, said in (
        (Field.LICENCE, "sí tengo carnet"),
        (Field.CITY, "Madrid"),
        (Field.AVAILABILITY, "tiempo completo"),
        (Field.SCHEDULE, "por la mañana"),
        (Field.EXPERIENCE_YEARS, "2 años"),
        (Field.EXPERIENCE_PLATFORM, "Glovo"),
        (Field.START_DATE, "el lunes"),
        (Field.NAME, "Juan Pérez"),
    ):
        chat.llm.updates.append(update((field, said)))
        call.hear(said)
    opening = call.opening()
    assert opening and opening.startswith("A ver si lo tengo todo bien.") and ";" not in opening


class _Item:
    def __init__(self, role, text, id):
        self.role, self.text_content, self.id = role, text, id


def test_what_was_said_over_the_assistants_sentence_is_read_with_the_next_turn():
    # LiveKit skips the reply to an answer that completes while the assistant is still talking, but
    # keeps the words; and the assistant's own message is added AFTER them, when it finishes. So the
    # skipped words sit before an assistant message, and only message ids say they were never answered.
    items = [
        _Item("assistant", "¿En qué ciudad vives?", "a1"),
        _Item("user", "En Valencia.", "u1"),
        _Item("user", "Tiempo completo.", "u2"),  # said over the end of the reply to u1
        _Item("assistant", "Valencia, genial. ¿Qué disponibilidad tienes?", "a2"),
        _Item("user", "Por la noche.", "u3"),
    ]
    assert unhandled_text(items, {"u1"}) == ("Tiempo completo. Por la noche.", ["u2", "u3"])


def test_what_has_been_answered_is_not_read_again():
    items = [
        _Item("user", "Sí.", "u1"),
        _Item("assistant", "¿Ciudad?", "a1"),
        _Item("user", "", "u2"),
        _Item("user", "No sé.", "u3"),
    ]
    text, ids = unhandled_text(items, {"u1"})
    assert text == "No sé." and ids == ["u2", "u3"]
    assert unhandled_text([], set()) == ("", [])
    assert unhandled_text(items, {"u1", "u2", "u3"}) == ("", [])
