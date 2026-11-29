"""Typed answers: the model reads what the candidate said, code checks the structured result.

The model interprets ("CDMX" is "Ciudad de México", "el lunes" is a date, "no tengo carnet pero
sí moto" is licence = no) and hands over a value in a fixed shape. Code then validates the
shape and applies the rules. This replaces matching the candidate's free text with patterns,
which is where most failures in the simulated-candidate runs came from.

The candidate's own words still travel with the value (`said`), are checked to really come
from their message, and are what gets stored and shown back.
"""

from datetime import date

from sazon_screening.core.models import Field, Market
from sazon_screening.core.outcomes import Outcome
from sazon_screening.core.validation import (
    FAR_OUT_DAYS,
    MAX_YEARS,
    Result,
    city,
    experience_platform,
    for_market,
    name,
)

LICENCE_VALUES = ("yes", "no", "in_process", "unclear")
AVAILABILITY_VALUES = ("full_time", "part_time", "weekends")
SCHEDULE_VALUES = ("morning", "afternoon", "evening", "flexible")


def typed(
    field: Field, value: object, *, today: date, market: Market | None = None, said: str = ""
) -> Result:
    """Validate a value the model has already interpreted. Never raises."""
    match field:
        case Field.LICENCE:
            v = str(value).strip().lower()
            if v == "yes":
                return Result(Outcome.OK, True)
            if v == "no":
                return Result(Outcome.LICENCE_NO, False)
            if v == "in_process":
                return Result(Outcome.LICENCE_IN_PROCESS)
            return Result(Outcome.UNREADABLE_LICENCE)
        case Field.CITY:
            text = str(value).strip() if isinstance(value, str) else ""
            if not text:
                return Result(Outcome.UNREADABLE_CITY)
            return for_market(city(text), said or text, market)
        case Field.AVAILABILITY:
            items = value if isinstance(value, list) else str(value or "").split(",")
            chosen = {str(i).strip().lower() for i in items if str(i).strip()}
            if not chosen or not chosen <= set(AVAILABILITY_VALUES):
                return Result(Outcome.AMBIGUOUS_AVAILABILITY)
            if {"full_time", "part_time"} <= chosen:
                return Result(Outcome.AMBIGUOUS_AVAILABILITY)
            return Result(Outcome.OK, [v for v in AVAILABILITY_VALUES if v in chosen])
        case Field.SCHEDULE:
            v = str(value).strip().lower()
            if v in SCHEDULE_VALUES:
                return Result(Outcome.OK, v)
            return Result(Outcome.AMBIGUOUS_SCHEDULE)
        case Field.EXPERIENCE_YEARS:
            if isinstance(value, bool):
                return Result(Outcome.INVALID_EXPERIENCE)
            try:
                years = int(str(value).strip())
            except ValueError:
                return Result(Outcome.INVALID_EXPERIENCE)
            if 0 <= years <= MAX_YEARS:
                return Result(Outcome.OK, years)
            return Result(Outcome.INVALID_EXPERIENCE)
        case Field.EXPERIENCE_PLATFORM:
            if value is None or str(value).strip().lower() in ("", "none", "null"):
                return Result(Outcome.OK, None)
            return experience_platform(str(value))
        case Field.START_DATE:
            try:
                start = date.fromisoformat(str(value).strip())
            except ValueError:
                return Result(Outcome.INVALID_START_DATE)
            if start < today:
                return Result(Outcome.DATE_IN_PAST)
            if (start - today).days > FAR_OUT_DAYS:
                return Result(
                    Outcome.DATE_FAR_OUT, start.isoformat(), note="start date over 60 days out"
                )
            return Result(Outcome.OK, start.isoformat())
        case Field.NAME:
            return name(str(value or ""))
