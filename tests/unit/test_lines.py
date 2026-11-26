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


# --- English, and the Spain/Mexico overlay -------------------------------------


def _placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", text))


def test_every_line_exists_in_both_languages_with_the_same_placeholders():
    assert set(LINES["es"]) == set(LINES["en"])
    for line_id in LINES["es"]:
        assert _placeholders(LINES["es"][line_id]) == _placeholders(LINES["en"][line_id]), line_id


@pytest.mark.parametrize("lang", ["es", "en"])
@pytest.mark.parametrize("market", ["es", "mx"])
def test_every_line_fits_messaging_rules_in_every_language_and_market(lang, market):
    for line_id in LINES[lang]:
        text = line(
            line_id, lang, market=market, city="Ciudad de México", name="Juan Pérez", summary="x"
        )
        assert len(text) <= MAX_CHARS, (lang, market, line_id, len(text))
        assert not EMOJI.search(text)
        assert "\n" not in text and "*" not in text and "#" not in text
        assert "{" not in text, (line_id, "an unfilled placeholder")


def test_the_overlay_is_word_swaps_that_cannot_touch_a_rule_or_a_placeholder():
    from sazon_screening.core import lines

    for (lang, _market), swaps in lines._VOCAB.items():  # pyright: ignore[reportPrivateUsage]
        assert lang in LINES
        for old, new in swaps:
            assert isinstance(old, str) and isinstance(new, str) and old
            assert not _placeholders(old) and not _placeholders(new), (
                "a swap never edits a variable"
            )
    # Same line ids for every market: the overlay changes words, never which lines exist.
    for lang in ("es", "en"):
        for market in ("es", "mx"):
            for line_id in LINES[lang]:
                shown = line(line_id, lang, market=market, city="C", name="N", summary="S")
                assert shown, line_id


def test_mexico_says_licencia_and_spain_says_carnet():
    assert "carnet" in line("ask_licence", "es", market="es")
    mx = line("ask_licence", "es", market="mx")
    assert "licencia de manejar" in mx and "carnet" not in mx
    assert "licence" in line("ask_licence", "en", market="es")
    assert "license" in line("ask_licence", "en", market="mx")
    assert "Guadalajara" in line("reask_city", "es", market="mx")
    assert "Madrid" in line("reask_city", "es", market="es")


def test_a_swap_never_changes_a_candidates_own_words():
    # A name that happens to contain a swapped word is a variable, filled in after the swaps.
    assert "Carnet" in line("close_qualified", "es", market="mx", name="Carnet Lopez")


def _full():
    return {
        Field.LICENCE: _valid(True),
        Field.CITY: _valid("Madrid"),
        Field.AVAILABILITY: _valid(["part_time", "weekends"]),
        Field.SCHEDULE: _valid("evening"),
        Field.EXPERIENCE_YEARS: _valid(1),
        Field.EXPERIENCE_PLATFORM: _valid("Glovo"),
        Field.START_DATE: _valid("2026-12-01"),
        Field.NAME: _valid("Ana García"),
    }


def test_the_english_readback_reads_naturally_and_pluralises():
    text = readback(_full(), "en")
    assert text.startswith("Let's recap what you told me: driver's licence: yes; city: Madrid;")
    assert "availability: part-time and weekends" in text
    assert "experience: 1 year at Glovo" in text
    assert "start: 1 December 2026" in text
    assert text.endswith("Is everything correct?")
    fields = _full() | {Field.EXPERIENCE_YEARS: _valid(3)}
    assert "3 years" in readback(fields, "en")


def test_the_spanish_readback_pluralises_too():
    assert "experiencia: 1 año en Glovo" in readback(_full(), "es")
    assert "experiencia: 3 años en Glovo" in readback(
        _full() | {Field.EXPERIENCE_YEARS: _valid(3)}, "es"
    )


def test_the_readback_follows_the_market_vocabulary():
    assert "carnet de conducir: sí" in readback(_full(), "es", "es")
    assert "licencia de manejar: sí" in readback(_full(), "es", "mx")
    assert "driver's license: yes" in readback(_full(), "en", "mx")


def test_approximate_dates_and_unvalidated_answers_read_back_in_english():
    fields = _full()
    fields[Field.START_DATE] = FieldValue(
        value="2026-12-01",
        status=FieldStatus.VALID,
        raw="sometime next week",
        note="approximate: next week",
    )
    fields[Field.NAME] = FieldValue(value=None, status=FieldStatus.NEEDS_REVIEW, raw="???")
    text = readback(fields, "en")
    assert (
        "sometime next week (approx. 1 December 2026; the exact day will be confirmed later)"
        in text
    )
    assert "name: ??? (to be reviewed)" in text
