import re

import pytest

from sazon_screening.core.lines import ASK_LINE, LINES, MAX_CHARS, line, readback
from sazon_screening.core.models import Field, FieldStatus, FieldValue
from sazon_screening.core.outcomes import RULES, Next

EMOJI = re.compile("[\U0001f300-\U0001faff☀-➿]")


def test_every_line_an_outcome_can_show_exists():
    needed = {r.line_id for r in RULES.values() if r.line_id}
    # A re-ask that runs out falls back to the close for its terminal step.
    needed |= {"close_needs_review" for r in RULES.values() if r.on_exhausted is Next.HAND_OFF}
    assert needed <= set(LINES["es"])


def test_every_field_has_a_question():
    assert set(ASK_LINE) == set(Field)
    assert set(ASK_LINE.values()) <= set(LINES["es"])


@pytest.mark.parametrize("line_id", sorted(LINES["es"]))
def test_lines_fit_messaging_rules(line_id):
    text = LINES["es"][line_id]
    assert (
        len(
            text.format(
                city="Ciudad de México", name="Juan Pérez", summary="ciudad: Ciudad de México"
            )
        )
        <= MAX_CHARS
    )
    assert not EMOJI.search(text), "an emoji only if the candidate uses one"
    assert "\n" not in text and "*" not in text and "#" not in text  # no markdown, no lists


def test_placeholders_are_filled():
    assert line("confirm_city", city="Madrid") == "¿Te refieres a Madrid?"
    with pytest.raises(KeyError):
        line("confirm_city")  # a missing variable is an error, never a literal "{city}"
    with pytest.raises(KeyError):
        line("no_such_line")


def _valid(value, raw="x"):
    return FieldValue(value=value, status=FieldStatus.VALID, raw=raw)


def test_readback_shows_every_answer_and_marks_unvalidated_ones():
    fields = {
        Field.LICENCE: _valid(True),
        Field.CITY: _valid("Madrid"),
        Field.AVAILABILITY: _valid(["part_time", "weekends"]),
        Field.SCHEDULE: _valid("evening"),
        Field.EXPERIENCE_YEARS: _valid(2),
        Field.EXPERIENCE_PLATFORM: _valid("Glovo"),
        Field.START_DATE: _valid("2026-12-01"),
        Field.NAME: FieldValue(value=None, status=FieldStatus.NEEDS_REVIEW, raw="???"),
    }
    text = readback(fields)
    for expected in [
        "sí",
        "Madrid",
        "medio tiempo y fines de semana",
        "noche",
        "2 años en Glovo",
        "1 de diciembre de 2026",
        "??? (por revisar)",
    ]:
        assert expected in text
    assert text.endswith("¿Está todo correcto?")


def test_readback_skips_the_platform_when_there_is_none():
    fields = {
        Field.LICENCE: _valid(True),
        Field.CITY: _valid("Madrid"),
        Field.AVAILABILITY: _valid(["full_time"]),
        Field.SCHEDULE: _valid("flexible"),
        Field.EXPERIENCE_YEARS: _valid(0),
        Field.EXPERIENCE_PLATFORM: _valid(None),
        Field.START_DATE: _valid("2026-12-01"),
        Field.NAME: _valid("Ana García"),
    }
    assert "experiencia: 0 años;" in readback(fields)


def test_a_relative_start_date_is_shown_with_the_candidates_own_words():
    fields = {
        Field.LICENCE: _valid(True),
        Field.CITY: _valid("Madrid"),
        Field.AVAILABILITY: _valid(["full_time"]),
        Field.SCHEDULE: _valid("flexible"),
        Field.EXPERIENCE_YEARS: _valid(0),
        Field.EXPERIENCE_PLATFORM: _valid(None),
        Field.START_DATE: _valid("2026-11-30", raw="la semana que viene"),
        Field.NAME: _valid("Ana García"),
    }
    assert "30 de noviembre de 2026 (dijiste: la semana que viene)" in readback(fields)
    fields[Field.START_DATE] = _valid("2026-12-01", raw="1 de diciembre")
    assert "(dijiste" not in readback(fields)


def test_an_approximate_start_date_is_shown_as_approximate_with_the_candidates_words():
    fields = {
        Field.LICENCE: _valid(True),
        Field.CITY: _valid("Madrid"),
        Field.AVAILABILITY: _valid(["full_time"]),
        Field.SCHEDULE: _valid("flexible"),
        Field.EXPERIENCE_YEARS: _valid(0),
        Field.EXPERIENCE_PLATFORM: _valid(None),
        Field.START_DATE: FieldValue(
            value="2026-11-30",
            status=FieldStatus.VALID,
            raw="la semana que viene",
            note="approximate: they said 'la semana que viene'; exact day to be confirmed",
        ),
        Field.NAME: _valid("Ana García"),
    }
    text = readback(fields)
    assert "la semana que viene (aprox. 30 de noviembre de 2026;" in text
    assert "el día exacto se confirmará después" in text
    assert text.index("la semana que viene") < text.index("30 de noviembre")  # their words lead
