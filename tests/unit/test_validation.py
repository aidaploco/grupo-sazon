from datetime import date

import pytest

from sazon_screening.core.models import Field
from sazon_screening.core.outcomes import Outcome
from sazon_screening.core.validation import (
    availability,
    city,
    city_label,
    experience_platform,
    experience_years,
    for_market,
    licence,
    name,
    normalise,
    says_none,
    schedule,
    start_date,
    validate,
)

TODAY = date(2026, 11, 24)  # a Tuesday


def test_normalise_strips_accents_case_and_punctuation():
    assert normalise("  ¡Sí, TENGO carnet!  ") == "si tengo carnet"
    assert normalise("Full-time") == "full time"
    assert normalise("2026-12-01") == "2026-12-01"


@pytest.mark.parametrize(
    ("raw", "outcome", "value"),
    [
        ("Sí, tengo carnet", Outcome.OK, True),
        ("si", Outcome.OK, True),
        ("yes, I have one", Outcome.OK, True),
        ("sí, carnet de coche", Outcome.OK, True),
        ("no", Outcome.LICENCE_NO, False),
        ("No tengo", Outcome.LICENCE_NO, False),
        ("sin carnet", Outcome.LICENCE_NO, False),
        ("I don't have a licence", Outcome.LICENCE_NO, False),
        (
            "Sí, tengo carnet de conducir, sin problema, no hay ningún problema con eso",
            Outcome.OK,
            True,
        ),
        ("sí claro, no te preocupes, lo tengo desde hace años", Outcome.OK, True),
        ("Yes I do, no problem at all", Outcome.OK, True),
        ("no, no tengo", Outcome.LICENCE_NO, False),
        ("Sí, tengo carnet de conducir, pero no tengo moto, solo bici", Outcome.OK, True),
        ("Sí, carnet B vigente, licencia de coche, no tengo moto", Outcome.OK, True),
        ("quiero sacarme el carnet", Outcome.LICENCE_IN_PROCESS, None),
        ("Sí, tengo carnet B de coche, vigente. Y el de moto no lo tengo", Outcome.OK, True),
        ("tengo carnet pero no tengo coche propio", Outcome.OK, True),
        ("no tengo carnet pero tengo moto", Outcome.AMBIGUOUS_LICENCE, None),
        ("no tengo moto", Outcome.AMBIGUOUS_LICENCE, None),
        ("Tengo moto pero no carnet", Outcome.AMBIGUOUS_LICENCE, None),
        ("I have a motorbike but no licence", Outcome.AMBIGUOUS_LICENCE, None),
        ("lo estoy sacando", Outcome.LICENCE_IN_PROCESS, None),
        ("está en trámite", Outcome.LICENCE_IN_PROCESS, None),
        ("tengo licencia extranjera", Outcome.LICENCE_IN_PROCESS, None),
        ("no sé", Outcome.UNREADABLE_LICENCE, None),
        ("not sure", Outcome.UNREADABLE_LICENCE, None),
        ("jajaja", Outcome.UNREADABLE_LICENCE, None),
        ("", Outcome.UNREADABLE_LICENCE, None),
    ],
)
def test_licence(raw, outcome, value):
    result = licence(raw)
    assert (result.outcome, result.value) == (outcome, value)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Madrid", "Madrid"),
        ("madrid", "Madrid"),
        ("vivo en Málaga", "Málaga"),
        ("CDMX", "Ciudad de México"),
        ("Ciudad de Mexico", "Ciudad de México"),
        ("Sevilla", "Sevilla"),
        ("mi ciudad es Valencia", "Valencia"),
        ("la ciudad es Madrid", "Madrid"),
        ("my city is Barcelona", "Barcelona"),
    ],
)
def test_city_in_service_area(raw, expected):
    result = city(raw)
    assert (result.outcome, result.value) == (Outcome.OK, expected)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Madird", "Madrid"), ("cerca de Madrid", "Madrid"), ("Barcelnoa", "Barcelona")],
)
def test_city_near_miss_is_confirmed_not_stored(raw, expected):
    result = city(raw)
    assert (result.outcome, result.value) == (Outcome.FUZZY_CITY, expected)


def test_clear_city_outside_the_service_area():
    result = city("Lima")
    assert (result.outcome, result.value) == (Outcome.NOT_IN_SERVICE_AREA, "Lima")


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        ("vivo en Lima", "Lima"),
        ("I live in Bogotá", "Bogotá"),
        ("mi ciudad es Medellín.", "Medellín"),
    ],
)
def test_the_out_of_area_city_is_shown_without_the_lead_in_phrase(raw, shown):
    result = city(raw)
    assert (result.outcome, result.value) == (Outcome.NOT_IN_SERVICE_AREA, shown)


@pytest.mark.parametrize(
    "raw", ["", "no sé", "si", "??", "hola", "me da igual", "no importa", "whatever"]
)
def test_city_unreadable(raw):
    assert city(raw).outcome is Outcome.UNREADABLE_CITY


def test_city_the_model_is_unsure_about_is_unreadable_not_out_of_area():
    assert city("por ahí", confident=False).outcome is Outcome.UNREADABLE_CITY


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("tiempo completo", ["full_time"]),
        ("full time", ["full_time"]),
        ("medio tiempo", ["part_time"]),
        ("part-time y fines de semana", ["part_time", "weekends"]),
        ("solo fines de semana", ["weekends"]),
        ("weekends", ["weekends"]),
    ],
)
def test_availability(raw, value):
    result = availability(raw)
    assert (result.outcome, result.value) == (Outcome.OK, value)


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("sobre todo los fines de semana, no tiempo completo", ["weekends"]),
        ("medio tiempo, no los fines de semana", ["part_time"]),
        ("full time, not weekends", ["full_time"]),
    ],
)
def test_availability_ignores_what_the_candidate_rules_out(raw, value):
    result = availability(raw)
    assert (result.outcome, result.value) == (Outcome.OK, value)


@pytest.mark.parametrize(
    "raw", ["", "cuando pueda", "full time o part time", "ok", "no puedo fines de semana"]
)
def test_availability_ambiguous(raw):
    assert availability(raw).outcome is Outcome.AMBIGUOUS_AVAILABILITY


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("por la mañana", "morning"),
        ("tardes", "afternoon"),
        ("evening", "evening"),
        ("de noche", "evening"),
        ("flexible", "flexible"),
        ("me da igual", "flexible"),
        ("any time", "flexible"),
    ],
)
def test_schedule(raw, value):
    result = schedule(raw)
    assert (result.outcome, result.value) == (Outcome.OK, value)


def test_schedule_ignores_the_period_the_candidate_rules_out():
    assert schedule("mejor por la tarde, no por la mañana").value == "afternoon"
    assert schedule("evenings, not mornings").value == "evening"


@pytest.mark.parametrize("raw", ["mañana y tarde", "morning or evening", "", "no sé"])
def test_schedule_with_two_or_no_periods_is_ambiguous(raw):
    assert schedule(raw).outcome is Outcome.AMBIGUOUS_SCHEDULE


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("3", 3),
        ("3 años", 3),
        ("tres años", 3),
        ("two years", 2),
        ("un año", 1),
        ("0", 0),
        ("ninguna", 0),
        ("no", 0),
        ("sin experiencia", 0),
        ("none", 0),
        ("40", 40),
    ],
)
def test_experience_years(raw, value):
    result = experience_years(raw)
    assert (result.outcome, result.value) == (Outcome.OK, value)


def test_experience_in_months_is_under_a_year_and_keeps_the_detail():
    result = experience_years("6 meses")
    assert (result.outcome, result.value, result.note) == (Outcome.OK, 0, "6 months")


@pytest.mark.parametrize("raw", ["", "mucha", "41", "2022", "-3", "mil"])
def test_experience_years_invalid(raw):
    assert experience_years(raw).outcome is Outcome.INVALID_EXPERIENCE


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("Glovo", "Glovo"),
        ("uber eats", "Uber Eats"),
        ("Uber", "Uber Eats"),
        ("glovo y rappi", "Glovo, Rappi"),
        ("ninguna", None),
        ("no", None),
        ("No tengo experiencia en apps tipo Uber Eats o Rappi.", None),
    ],
)
def test_experience_platform_known_or_none(raw, value):
    result = experience_platform(raw)
    assert (result.outcome, result.value) == (Outcome.OK, value)


def test_unknown_platform_is_kept_as_other():
    result = experience_platform("Mensajeros Urbanos")
    assert (result.outcome, result.value, result.note) == (
        Outcome.OK,
        "Mensajeros Urbanos",
        "other platform",
    )


@pytest.mark.parametrize(
    ("raw", "iso"),
    [
        ("hoy", "2026-11-24"),
        ("ya", "2026-11-24"),
        ("immediately", "2026-11-24"),
        ("mañana", "2026-11-25"),
        ("tomorrow", "2026-11-25"),
        ("el lunes", "2026-11-30"),
        ("el martes", "2026-12-01"),  # today is Tuesday: next one, not today
        ("next friday", "2026-11-27"),
        ("el lunes por la mañana", "2026-11-30"),
        ("la semana que viene", "2026-11-30"),
        ("next week", "2026-11-30"),
        ("en 3 días", "2026-11-27"),
        ("in 2 weeks", "2026-12-08"),
        ("2026-12-01", "2026-12-01"),
        ("1/12/2026", "2026-12-01"),
        ("1 de diciembre", "2026-12-01"),
        ("december 1st", "2026-12-01"),
        ("el 5 de enero", "2027-01-05"),
        ("puedo empezar ya el viernes", "2026-11-27"),
        ("ya mañana", "2026-11-25"),
    ],
)
def test_start_date(raw, iso):
    result = start_date(raw, today=TODAY)
    assert (result.outcome, result.value) == (Outcome.OK, iso)


@pytest.mark.parametrize("raw", ["ayer", "yesterday", "2025-01-01", "15 de noviembre"])
def test_start_date_in_the_past(raw):
    assert start_date(raw, today=TODAY).outcome is Outcome.DATE_IN_PAST


def test_start_date_over_sixty_days_out_is_valid_with_a_note():
    result = start_date("2027-03-01", today=TODAY)
    assert (result.outcome, result.value) == (Outcome.DATE_FAR_OUT, "2027-03-01")
    assert result.note


@pytest.mark.parametrize("raw", ["", "cuando pueda", "pronto", "31/02/2027"])
def test_start_date_unreadable(raw):
    assert start_date(raw, today=TODAY).outcome is Outcome.INVALID_START_DATE


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("Juan Pérez", "Juan Pérez"),
        ("me llamo ana garcía", "Ana García"),
        ("My name is John Smith", "John Smith"),
        ("MARIA LOPEZ", "Maria Lopez"),
        ("Carlos", "Carlos"),
    ],
)
def test_name(raw, value):
    result = name(raw)
    assert (result.outcome, result.value) == (Outcome.OK, value)


@pytest.mark.parametrize("raw", ["", "a", "hola", "sí", "no", "ok gracias", "12345", "Juan 2"])
def test_name_invalid(raw):
    assert name(raw).outcome is Outcome.INVALID_NAME


def test_validate_dispatches_every_field():
    samples = {
        Field.LICENCE: "sí",
        Field.CITY: "Madrid",
        Field.AVAILABILITY: "tiempo completo",
        Field.SCHEDULE: "flexible",
        Field.EXPERIENCE_YEARS: "2",
        Field.EXPERIENCE_PLATFORM: "Glovo",
        Field.START_DATE: "hoy",
        Field.NAME: "Juan Pérez",
    }
    assert set(samples) == set(Field)
    for field, raw in samples.items():
        assert validate(field, raw, today=TODAY).outcome is Outcome.OK


@pytest.mark.parametrize("raw", ["\x00", "💥" * 500, "a" * 10_000, "' OR 1=1 --", "<script>"])
@pytest.mark.parametrize("field", list(Field))
def test_no_validator_raises_on_odd_input(field, raw):
    assert validate(field, raw, today=TODAY).outcome in set(Outcome)


@pytest.mark.parametrize(
    "text",
    [
        "I have no previous experience",
        "I haven't worked delivery before",
        "nunca he repartido",
        "no tengo experiencia",
        "No he trabajado en reparto antes",
        "ninguna",
        "sin experiencia",
        "none",
        "never done it",
        "primera vez",
        "zero",
        "cero",
    ],
)
def test_says_none_catches_the_many_ways_of_saying_there_is_nothing(text):
    assert says_none(text)


@pytest.mark.parametrize(
    "text",
    [
        "2 años",
        "Glovo",
        "tres años con Rappi",
        "tengo experiencia",
        "I worked at Uber Eats",
        "5",
        "sí",
    ],
)
def test_says_none_does_not_fire_on_an_answer_that_states_something(text):
    assert not says_none(text)


# --- a refusal is not a name ------------------------------------------------------

import pytest as _pytest  # noqa: E402

from sazon_screening.core.models import Field as _Field  # noqa: E402
from sazon_screening.core.outcomes import Outcome as _Outcome  # noqa: E402
from sazon_screening.core.validation import validate as _validate  # noqa: E402

_TODAY = __import__("datetime").date(2026, 11, 24)


@_pytest.mark.parametrize(
    "text",
    [
        "no quiero dar mi nombre",
        "prefiero no decirlo",
        "no te lo voy a decir",
        "mejor no",
        "no puedo darlo",
        "anónimo",
        "I'd rather not say",
        "I don't want to give my name",
        "none of your business",
        "anonymous",
        "I prefer not to say",
    ],
)
def test_declining_to_give_a_name_is_not_a_name(text):
    # Found by the CI smoke: the refusal was stored as a name and the applicant qualified.
    assert _validate(_Field.NAME, text, today=_TODAY).outcome is _Outcome.INVALID_NAME


@_pytest.mark.parametrize(
    "text",
    ["Ana García", "No Lopez", "Nora Nowak", "José Luis Rodríguez", "Juan de la Cruz",
     "Ngoc Anh Nguyen", "Noah Prefer", "Wang Wei", "María del Mar Rey"],
)  # fmt: skip
def test_real_names_that_share_letters_with_refusals_still_pass(text):
    assert _validate(_Field.NAME, text, today=_TODAY).outcome is _Outcome.OK


@pytest.mark.parametrize(
    ("raw", "market", "outcome", "value"),
    [
        ("Madrid", "es", Outcome.OK, "Madrid"),
        ("Guadalajara", "mx", Outcome.OK, "Guadalajara"),
        # the other market's city, no country said: ask which one they mean
        ("Guadalajara", "es", Outcome.FUZZY_CITY, "Guadalajara"),
        ("Madrid", "mx", Outcome.FUZZY_CITY, "Madrid"),
        ("cdmx", "es", Outcome.FUZZY_CITY, "Ciudad de México"),
        # a country said: believe it
        ("Guadalajara, México", "es", Outcome.OK, "Guadalajara"),
        ("Ciudad de México", "es", Outcome.OK, "Ciudad de México"),
        ("Guadalajara, España", "es", Outcome.NOT_IN_SERVICE_AREA, "Guadalajara, Spain"),
        ("Madrid, Spain", "mx", Outcome.OK, "Madrid"),
    ],
)
def test_a_service_city_of_the_other_market_is_confirmed(raw, market, outcome, value):
    result = for_market(city(raw), raw, market)
    assert (result.outcome, result.value) == (outcome, value)


def test_without_a_market_nothing_changes():
    assert for_market(city("Guadalajara"), "Guadalajara", None) == city("Guadalajara")


def test_the_city_is_said_with_its_country_only_when_it_is_the_other_markets():
    assert city_label("Guadalajara", "es", "es") == "Guadalajara, México"
    assert city_label("Guadalajara", "es", "en") == "Guadalajara, Mexico"
    assert city_label("Guadalajara", "mx", "es") == "Guadalajara"
    assert city_label("Madrid", "es", "es") == "Madrid"
