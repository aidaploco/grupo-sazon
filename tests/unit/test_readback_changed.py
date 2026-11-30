"""The short confirmation after a correction at the read-back."""

from sazon_screening.core.lines import readback_changed
from sazon_screening.core.models import Field, FieldStatus, FieldValue


def item(value, raw=None, status=FieldStatus.VALID):
    return FieldValue(value=value, status=status, raw=raw if raw is not None else str(value))


def test_a_changed_name_is_said_as_a_sentence_in_english():
    text = readback_changed([(Field.NAME, item("Diego Martinez"))], "en", "mx")
    assert text == "Okay, so your full name is Diego Martinez. Is everything else correct?"


def test_two_changes_are_joined():
    text = readback_changed(
        [(Field.CITY, item("Guadalajara")), (Field.AVAILABILITY, item(["weekends"]))], "en", "mx"
    )
    assert (
        text
        == "Okay, so you live in Guadalajara and you're available on weekends. Is everything else correct?"
    )


def test_spanish_follows_the_market_and_the_wording():
    spain = readback_changed([(Field.LICENCE, item(True))], "es", "es")
    mexico = readback_changed([(Field.LICENCE, item(True))], "es", "mx")
    assert spain == "Vale, entonces tienes carnet de conducir. ¿Todo lo demás está bien?"
    assert "licencia" in mexico and "carnet" not in mexico


def test_every_field_has_a_phrase_in_both_languages():
    values = {
        Field.LICENCE: item(False),
        Field.CITY: item("Madrid"),
        Field.AVAILABILITY: item(["full_time"]),
        Field.SCHEDULE: item("evening"),
        Field.EXPERIENCE_YEARS: item(1),
        Field.EXPERIENCE_PLATFORM: item("Glovo"),
        Field.START_DATE: item("2026-12-07"),
        Field.NAME: item("Ana Ruiz"),
    }
    for lang in ("en", "es"):
        for field, value in values.items():
            said = readback_changed([(field, value)], lang, "es")
            assert said and "{" not in said and "None" not in said, (lang, field, said)
    assert "no delivery" not in readback_changed([(Field.EXPERIENCE_PLATFORM, item(None))], "en")


def test_an_answer_set_aside_is_said_as_noted_for_the_recruiter():
    said = readback_changed(
        [(Field.AVAILABILITY, item(None, "just one saturday", FieldStatus.NEEDS_REVIEW))], "en"
    )
    assert "noted for the recruiter" in said and "just one saturday" in said
