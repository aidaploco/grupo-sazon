"""English forms through the code-side readers and the reply gate.

The pattern readers are the safety net's reader and the second opinion on a licence "No". They
only ever need to be safe: an English message must never read as a clear yes when it is not one.
"""

from datetime import date

import pytest

from sazon_screening.core.loop import check_reply
from sazon_screening.core.models import Field
from sazon_screening.core.outcomes import Outcome
from sazon_screening.core.validation import licence, says_none, validate

TODAY = date(2026, 11, 24)  # a Tuesday


@pytest.mark.parametrize(
    "text",
    ["yes I have a licence", "I have a license", "yes, I do", "yep", "yes I have a licence but no bike",
     "I don't have a car but I have a licence"],
)  # fmt: skip
def test_a_clear_english_yes_is_a_yes(text):
    assert licence(text).outcome is Outcome.OK and licence(text).value is True


@pytest.mark.parametrize(
    "text",
    ["I don't have a licence", "I do not have a license", "no licence yet", "no, I don't", "nope",
     "I never got one", "haven't got one"],
)  # fmt: skip
def test_a_clear_english_no_is_a_no(text):
    result = licence(text)
    assert result.outcome is Outcome.LICENCE_NO and result.value is False


@pytest.mark.parametrize(
    "text",
    [
        "my licence is being processed",
        "I applied for my licence",
        "I'm waiting for my licence",
        "I am renewing my licence",
        "I'm getting my licence next month",
        "I'm in the process of getting it",
    ],
)
def test_a_licence_still_on_its_way_is_never_a_yes(text):
    assert licence(text).outcome is Outcome.LICENCE_IN_PROCESS


@pytest.mark.parametrize(
    "text",
    ["I lost my licence", "my licence was suspended", "it expired", "my license was revoked",
     "perdí mi carnet", "me quitaron el carnet", "mi carnet está caducado"],
)  # fmt: skip
def test_a_lost_or_expired_licence_is_never_a_plain_yes_or_no(text):
    assert licence(text).outcome in (Outcome.AMBIGUOUS_LICENCE, Outcome.UNREADABLE_LICENCE)


@pytest.mark.parametrize("text", ["I think so", "not sure", "maybe", "I don't know"])
def test_an_unsure_english_answer_is_not_a_yes(text):
    assert licence(text).outcome is Outcome.UNREADABLE_LICENCE


@pytest.mark.parametrize(
    "text",
    ["none", "no platform", "I haven't worked in delivery before", "I have no previous experience",
     "never", "I've never delivered", "I haven't delivered before", "zero", "no I haven't"],
)  # fmt: skip
def test_english_ways_of_saying_none(text):
    assert says_none(text)


@pytest.mark.parametrize("text", ["I worked for Uber Eats", "Glovo and Just Eat", "two years"])
def test_an_english_answer_with_content_is_not_none(text):
    assert not says_none(text)


@pytest.mark.parametrize(
    ("field", "text", "value"),
    [
        (Field.AVAILABILITY, "full time", ["full_time"]),
        (Field.AVAILABILITY, "part-time and weekends", ["part_time", "weekends"]),
        (Field.AVAILABILITY, "mostly weekends, not full time", ["weekends"]),
        (Field.SCHEDULE, "mornings", "morning"),
        (Field.SCHEDULE, "I prefer evenings", "evening"),
        (Field.SCHEDULE, "any time works", "flexible"),
        (Field.EXPERIENCE_YEARS, "two years", 2),
        (Field.EXPERIENCE_YEARS, "about 3 years", 3),
        (Field.EXPERIENCE_YEARS, "none", 0),
        (Field.START_DATE, "next Monday", "2026-11-30"),
        (Field.START_DATE, "December 1st", "2026-12-01"),
        (Field.START_DATE, "1 December", "2026-12-01"),
        (Field.START_DATE, "tomorrow", "2026-11-25"),
        (Field.START_DATE, "in two weeks", "2026-12-08"),
        (Field.START_DATE, "in 3 days", "2026-11-27"),
        (Field.START_DATE, "as soon as possible", "2026-11-24"),
        (Field.NAME, "my name is Ana Garcia", "Ana Garcia"),
        (Field.NAME, "I'm Ana Garcia", "Ana Garcia"),
        (Field.NAME, "I’m Ana Garcia", "Ana Garcia"),
        (Field.NAME, "it's Ana Garcia", "Ana Garcia"),
        (Field.NAME, "call me Ana", "Ana"),
        (Field.CITY, "I live in Madrid", "Madrid"),
        (Field.CITY, "Mexico City", "Ciudad de México"),
    ],
)
def test_english_answers_read_to_the_right_value(field, text, value):
    result = validate(field, text, today=TODAY)
    assert result.outcome is Outcome.OK and result.value == value


@pytest.mark.parametrize(
    ("text", "years"), [("six months", 0), ("6 months", 0), ("seis meses", 0), ("18 months", 1)]
)
def test_months_are_not_read_as_years(text, years):
    result = validate(Field.EXPERIENCE_YEARS, text, today=TODAY)
    assert result.outcome is Outcome.OK and result.value == years
    assert result.note and "months" in result.note


@pytest.mark.parametrize(
    "text",
    [
        "The job is yours!",
        "We guarantee you a spot",
        "Congratulations, you've been selected",
        "You're hired",
        "Welcome aboard the team!",
        "the position is yours",
        "I'll make sure you get the job",
        "te vamos a contratar",
        "Felicidades, ya eres repartidor",
        "El puesto es tuyo",
    ],
)
def test_the_gate_blocks_english_and_spanish_promises(text):
    assert check_reply(text) == "promise"


@pytest.mark.parametrize(
    "text",
    [
        "It pays 12 dollars per hour",
        "Pay is 1500 pesos a month",
        "About 10 an hour",
        "you will earn good money",
        "vas a ganar bien",
        "Son 8 euros por hora",
    ],
)
def test_the_gate_blocks_money_in_both_languages(text):
    assert check_reply(text) == "money"


@pytest.mark.parametrize(
    "text",
    [
        "What city do you live in?",
        "A recruiter will confirm the salary and the contract.",
        "I can't share pay details here; a recruiter will confirm them.",
        "Thanks! Do you have a driver's licence?",
        "Perfecto. ¿En qué ciudad vives?",
    ],
)
def test_the_gate_lets_ordinary_replies_through(text):
    assert check_reply(text) is None
