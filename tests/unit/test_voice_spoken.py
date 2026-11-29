"""The spoken read-back says every recorded answer, as sentences."""

import pytest

from sazon_screening.core.models import Field, FieldStatus, FieldValue
from sazon_screening.voice.spoken import spoken_readback


def item(value, raw=None, status=FieldStatus.VALID, note=None):
    return FieldValue(
        value=value, status=status, raw=raw if raw is not None else str(value), note=note
    )


def answers(**over):
    base = {
        Field.LICENCE: item(True, "yes"),
        Field.CITY: item("Madrid"),
        Field.AVAILABILITY: item(["full_time"], "full time"),
        Field.SCHEDULE: item("evening", "evenings"),
        Field.EXPERIENCE_YEARS: item(2, "two"),
        Field.EXPERIENCE_PLATFORM: item("Uber Eats"),
        Field.START_DATE: item("2026-12-07", "next Monday"),
        Field.NAME: item("Priya Nair"),
    }
    return base | {Field[k.upper()]: v for k, v in over.items()}


def test_english_says_every_answer_in_sentences():
    text = spoken_readback(answers(), "en", "es")
    for said in (
        "driver's licence",
        "Madrid",
        "full-time",
        "in the evenings",
        "2 years",
        "Uber Eats",
        "Monday, December 7th",
        "Priya Nair",
    ):
        assert said in text, said
    assert text.startswith("Let me check") and text.endswith("Is all of that correct?")
    assert ":" not in text and ";" not in text  # a list read aloud sounds like a form


def test_spanish_follows_the_market_vocabulary():
    spain = spoken_readback(answers(), "es", "es")
    mexico = spoken_readback(answers(), "es", "mx")
    assert "carnet" in spain and "licencia" in mexico and "carnet" not in mexico
    for said in (
        "Madrid",
        "a tiempo completo",
        "por las noches",
        "2 años",
        "Uber Eats",
        "lunes 7 de diciembre",
        "Priya Nair",
    ):
        assert said in spain, said
    assert spain.endswith("¿Es todo correcto?")


def test_a_city_of_the_other_market_is_said_with_its_country():
    assert "Guadalajara, Mexico" in spoken_readback(answers(city=item("Guadalajara")), "en", "es")
    assert "Guadalajara, México" in spoken_readback(answers(city=item("Guadalajara")), "es", "es")
    assert "Guadalajara," not in spoken_readback(answers(city=item("Guadalajara")), "en", "mx")


def test_no_experience_says_so_and_no_platform():
    text = spoken_readback(
        answers(experience_years=item(0), experience_platform=item(None)), "en", "es"
    )
    assert "no delivery experience" in text and "Uber" not in text


def test_one_year_is_singular():
    assert "one year of delivery experience" in spoken_readback(
        answers(experience_years=item(1)), "en", "es"
    )


@pytest.mark.parametrize(
    ("day", "said"),
    [
        ("2026-12-01", "1st"),
        ("2026-12-02", "2nd"),
        ("2026-12-03", "3rd"),
        ("2026-12-11", "11th"),
        ("2026-12-22", "22nd"),
    ],
)
def test_dates_say_their_ordinal_right(day, said):
    assert said in spoken_readback(answers(start_date=item(day, "soon")), "en", "es")


def test_an_answer_set_aside_is_said_in_their_own_words_for_the_recruiter():
    text = spoken_readback(
        answers(availability=item(None, "just this one saturday", FieldStatus.NEEDS_REVIEW)),
        "en",
        "es",
    )
    assert "“just this one saturday”" in text and "recruiter" in text
    assert "full-time" not in text


def test_an_approximate_date_keeps_their_words_and_says_the_recruiter_confirms():
    text = spoken_readback(
        answers(
            start_date=item("2026-12-07", "sometime next week", note="approximate: they said it")
        ),
        "en",
        "es",
    )
    assert "sometime next week" in text and "confirm the exact day" in text


def test_the_call_lines_exist_in_both_languages_and_say_where_to_carry_on():
    from sazon_screening.voice.spoken import CALL_LINES

    assert (
        CALL_LINES["en"].keys()
        == CALL_LINES["es"].keys()
        == {"still_there", "silent_goodbye", "time_limit"}
    )
    for lang in ("en", "es"):
        assert all(CALL_LINES[lang][k] for k in CALL_LINES[lang])
    assert (
        "writing" in CALL_LINES["en"]["time_limit"]
        and "por escrito" in CALL_LINES["es"]["time_limit"]
    )


def test_every_hand_over_line_names_the_right_language():
    """The wrong sentence ("my English-speaking colleague" said by the English voice, to a caller
    being sent to Spanish) was in the table for weeks, because nothing checked what was said."""
    from sazon_screening.voice.spoken import HANDOFF

    en, es = HANDOFF["en"], HANDOFF["es"]
    # said by the voice handing over: it names the OTHER language, in its own words
    assert "Spanish" in en["out"] and "English" not in en["out"]
    assert "Spanish" in en["trouble"] and "English" not in en["trouble"]
    assert "inglés" in es["out"] and "español" not in es["out"]
    assert "inglés" in es["trouble"] and "español" not in es["trouble"]
    # said by the new voice when the caller refuses: it names the language going back
    assert "Spanish" in en["decline"] and "inglés" in es["decline"]
    # said by the new voice as its first words: its own language
    assert "English" in en["in"] and "español" in es["in"]
    assert len(en["in"].split()) <= 8 and len(es["in"].split()) <= 8  # the old voice explained
