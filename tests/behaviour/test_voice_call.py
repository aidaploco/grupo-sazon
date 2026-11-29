"""One call without audio: `Call` runs the same turns as the chat, once per heard sentence."""

from sazon_screening.core.lines import LINES
from sazon_screening.core.models import Field
from sazon_screening.voice.call import (
    Call,
    MissWatch,
    SilenceWatch,
    answer_to_switch,
    english_evidence,
    switch_request,
)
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


def test_asking_for_the_other_language_is_a_switch_request():
    asks_spanish = [
        "Spanish please",
        "Can we do this in Spanish, please?",
        "Could we continue in Spanish?",
        "En español",
        "Do you speak Spanish?",
    ]
    for text in asks_spanish:
        assert switch_request(text, "en") == "es", text
    for text in [
        "English, please",
        "Puedo hablar en inglés?",
        "En inglés por favor",
        "Prefiero seguir en inglés",
    ]:
        assert switch_request(text, "es") == "en", text


def test_mentioning_a_language_in_an_answer_is_not_a_switch_request():
    assert (
        switch_request("I speak Spanish at home and I have two years of experience", "en") is None
    )
    assert (
        switch_request("Trabajé con una empresa inglesa durante varios años en Madrid", "es")
        is None
    )
    assert switch_request("Yes, I live in Madrid", "en") is None


def test_asking_for_the_language_already_being_spoken_is_nothing():
    assert switch_request("Spanish please", "es") is None
    assert switch_request("English please", "en") is None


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


def test_two_misses_in_a_row_are_worth_an_offer_and_a_heard_word_starts_over():
    watch = MissWatch()
    assert [watch.missed(), watch.missed()] == [False, True]
    watch.heard()
    assert watch.missed() is False


def test_the_answer_to_shall_we_continue_in_spanish():
    for yes in ["sí", "Sí, claro", "vale", "yes", "yeah sure", "sí, en español", "español"]:
        assert answer_to_switch(yes, "es") == "yes", yes
    for no in ["no", "no, gracias", "English please", "inglés", "mejor en inglés"]:
        assert answer_to_switch(no, "es") == "no", no
    # a real answer to the screening question means they are already speaking it
    for other in [
        "tengo carnet de conducir",
        "vivo en Madrid",
        "tiempo completo",
        "no tengo carnet",
    ]:
        assert answer_to_switch(other, "es") == "other", other
    assert answer_to_switch("", "es") == "other"


def test_the_answer_to_shall_we_continue_in_english():
    assert answer_to_switch("yes please", "en") == "yes"
    assert answer_to_switch("no, Spanish", "en") == "no"
    assert answer_to_switch("sí", "en") == "yes"  # agreeing, whatever the language
    assert answer_to_switch("I live in Madrid", "en") == "other"


def test_only_clear_english_counts_as_english_in_a_spanish_call():
    assert english_evidence("Yes, I have a driver's licence and I live in Madrid")
    assert not english_evidence("Hello?")  # one word is nothing
    assert not english_evidence("full time")  # what a Spanish speaker says anyway
    assert not english_evidence("Tengo licence y vivo en Madrid")  # Spanish words in it


def test_the_pending_question_is_asked_again_in_the_new_language(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    call.hear("sí")  # consent: the licence question is now waiting
    assert call.pending_question("es") == ES["ask_licence"]
    assert call.pending_question("en") == LINES["en"]["ask_licence"]
    call.set_language("en")
    assert chat.record.language == "en"
    assert call.pending_question("en") == LINES["en"]["ask_licence"]


def test_a_pending_city_confirmation_is_asked_again_with_its_country(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    call.hear("sí")
    chat.llm.updates.append(update((Field.LICENCE, "sí tengo carnet")))
    call.hear("sí tengo carnet")
    chat.llm.updates.append(update((Field.CITY, "Guadalajara")))
    call.hear("Guadalajara")  # a city of the other market: asked to confirm
    assert call.pending_question("en") == "Do you mean Guadalajara, Mexico?"
    assert call.pending_question("es") == "¿Te refieres a Guadalajara, México?"


def test_the_opening_is_not_stored_a_second_time_by_the_voice(store, postgres_url):
    chat, call = new_call(store, postgres_url)
    before = len(store.all_messages(chat.id))
    call.record_spoken(chat.opening or "", "opening", "es")  # the page already stored it
    assert len(store.all_messages(chat.id)) == before
    call.record_spoken("¿Sigues ahí?", "still_there", "es")  # other lines are kept
    assert len(store.all_messages(chat.id)) == before + 1


def test_recognition_is_told_the_words_that_matter():
    from sazon_screening.voice.terms import KEYTERMS

    for word in ("Guadalajara", "Monterrey", "Madrid", "CDMX", "Glovo", "Uber Eats", "Rappi"):
        assert word in KEYTERMS
    assert len(KEYTERMS) <= 100  # Deepgram's limit
