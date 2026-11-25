"""The typed-answer validators, directly: the shape of every value the model may hand over."""

from datetime import date, timedelta

import pytest

from sazon_screening.core.models import Field
from sazon_screening.core.outcomes import Outcome
from sazon_screening.core.typed import typed

TODAY = date(2026, 11, 24)


def check(field, value, outcome, expected=None):
    result = typed(field, value, today=TODAY)
    assert (result.outcome, result.value) == (outcome, expected), (field, value)
    return result


@pytest.mark.parametrize(
    ("value", "outcome", "expected"),
    [
        ("yes", Outcome.OK, True),
        (" YES ", Outcome.OK, True),
        ("no", Outcome.LICENCE_NO, False),
        ("in_process", Outcome.LICENCE_IN_PROCESS, None),
        ("unclear", Outcome.UNREADABLE_LICENCE, None),
        ("maybe", Outcome.UNREADABLE_LICENCE, None),
        ("sí", Outcome.UNREADABLE_LICENCE, None),  # only the fixed words are accepted
        (None, Outcome.UNREADABLE_LICENCE, None),
    ],
)
def test_licence(value, outcome, expected):
    check(Field.LICENCE, value, outcome, expected)


@pytest.mark.parametrize(
    ("value", "outcome", "expected"),
    [
        ("Madrid", Outcome.OK, "Madrid"),
        ("Ciudad de México", Outcome.OK, "Ciudad de México"),
        ("cdmx", Outcome.OK, "Ciudad de México"),
        ("Lima", Outcome.NOT_IN_SERVICE_AREA, "Lima"),
        ("", Outcome.UNREADABLE_CITY, None),
        ("   ", Outcome.UNREADABLE_CITY, None),
        (None, Outcome.UNREADABLE_CITY, None),
        (5, Outcome.UNREADABLE_CITY, None),
        (["Madrid"], Outcome.UNREADABLE_CITY, None),
    ],
)
def test_city(value, outcome, expected):
    check(Field.CITY, value, outcome, expected)


@pytest.mark.parametrize(
    ("value", "outcome", "expected"),
    [
        (["weekends", "part_time"], Outcome.OK, ["part_time", "weekends"]),  # canonical order
        (["full_time"], Outcome.OK, ["full_time"]),
        ("part_time, weekends", Outcome.OK, ["part_time", "weekends"]),
        (["Full_Time"], Outcome.OK, ["full_time"]),
        ([], Outcome.AMBIGUOUS_AVAILABILITY, None),
        (None, Outcome.AMBIGUOUS_AVAILABILITY, None),
        (["full_time", "part_time"], Outcome.AMBIGUOUS_AVAILABILITY, None),
        (["sometimes"], Outcome.AMBIGUOUS_AVAILABILITY, None),
        (["full_time", "sometimes"], Outcome.AMBIGUOUS_AVAILABILITY, None),
    ],
)
def test_availability(value, outcome, expected):
    check(Field.AVAILABILITY, value, outcome, expected)


@pytest.mark.parametrize("value", ["morning", "afternoon", "evening", "flexible", " Evening "])
def test_schedule_accepts_the_four_values(value):
    check(Field.SCHEDULE, value, Outcome.OK, value.strip().lower())


@pytest.mark.parametrize("value", ["night", "mañana", "", None, ["morning"]])
def test_schedule_rejects_anything_else(value):
    check(Field.SCHEDULE, value, Outcome.AMBIGUOUS_SCHEDULE)


@pytest.mark.parametrize(
    ("value", "outcome", "expected"),
    [
        (0, Outcome.OK, 0),
        (3, Outcome.OK, 3),
        (40, Outcome.OK, 40),
        ("3", Outcome.OK, 3),
        (41, Outcome.INVALID_EXPERIENCE, None),
        (-1, Outcome.INVALID_EXPERIENCE, None),
        (True, Outcome.INVALID_EXPERIENCE, None),  # a bool is not a number of years
        ("x", Outcome.INVALID_EXPERIENCE, None),
        ("2.5", Outcome.INVALID_EXPERIENCE, None),
        (None, Outcome.INVALID_EXPERIENCE, None),
    ],
)
def test_experience_years(value, outcome, expected):
    check(Field.EXPERIENCE_YEARS, value, outcome, expected)


@pytest.mark.parametrize("value", [None, "", "none", "None", "null"])
def test_no_platform_is_a_real_answer(value):
    check(Field.EXPERIENCE_PLATFORM, value, Outcome.OK, None)


def test_platform_names():
    check(Field.EXPERIENCE_PLATFORM, "Glovo", Outcome.OK, "Glovo")
    check(Field.EXPERIENCE_PLATFORM, "Uber Eats, Rappi", Outcome.OK, "Uber Eats, Rappi")
    other = check(Field.EXPERIENCE_PLATFORM, "Mensajeros Urbanos", Outcome.OK, "Mensajeros Urbanos")
    assert other.note == "other platform"


def test_start_date_boundaries():
    check(Field.START_DATE, TODAY.isoformat(), Outcome.OK, TODAY.isoformat())
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    check(Field.START_DATE, tomorrow, Outcome.OK, tomorrow)
    check(Field.START_DATE, (TODAY - timedelta(days=1)).isoformat(), Outcome.DATE_IN_PAST)
    limit = (TODAY + timedelta(days=60)).isoformat()
    check(Field.START_DATE, limit, Outcome.OK, limit)
    far = (TODAY + timedelta(days=61)).isoformat()
    result = check(Field.START_DATE, far, Outcome.DATE_FAR_OUT, far)
    assert result.note


@pytest.mark.parametrize("value", ["not a date", "", None, "2026-02-30", "27/11/2026", "mañana"])
def test_start_date_must_be_an_iso_date(value):
    check(Field.START_DATE, value, Outcome.INVALID_START_DATE)


def test_the_compact_iso_form_is_also_a_valid_date():
    # 20261127 is ISO 8601 basic format, so accepting it is correct, not a leak.
    check(Field.START_DATE, "20261127", Outcome.OK, "2026-11-27")


def test_name():
    check(Field.NAME, "Ana García", Outcome.OK, "Ana García")
    for bad in ("hola", "", None, "12345", "a"):
        check(Field.NAME, bad, Outcome.INVALID_NAME)


@pytest.mark.parametrize("value", [object(), {}, [], [[]], 3.5, b"bytes", "\x00", "💥" * 500])
@pytest.mark.parametrize("field", list(Field))
def test_no_value_of_any_type_makes_it_raise(field, value):
    assert typed(field, value, today=TODAY).outcome in set(Outcome)
