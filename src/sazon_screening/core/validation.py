"""One pure function per field: raw text in, `Result(outcome, value)` out.

The model only reads what the candidate typed and hands it over as raw text. These
functions are where an answer becomes a stored value or a failure, so they never
call a model, never touch the clock (the caller passes `today`) and never raise on
odd input: anything they cannot read is an `Outcome`, not an exception.

M1 covers Spanish forms and the common English ones. M3 widens the synonym lists
once the real model has shown which phrasings actually come back.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from difflib import get_close_matches

from pydantic import JsonValue

from sazon_screening.core.areas import LOOKUP
from sazon_screening.core.models import Field, Lang, Market
from sazon_screening.core.outcomes import Outcome

MAX_YEARS = 40
FAR_OUT_DAYS = 60


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    value: JsonValue = None
    note: str | None = None


def normalise(text: str) -> str:
    """Lowercase, strip accents and punctuation, collapse spaces: what we match on."""
    text = unicodedata.normalize("NFKD", text.lower().replace("'", "").replace("’", ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^a-z0-9/.\- ]+", " ", text)
    text = re.sub(r"(?<![0-9])[.\-]|[.\-](?![0-9])", " ", text)  # keep dates and decimals
    return re.sub(r"\s+", " ", text).strip()


def _has(pattern: str, text: str) -> bool:
    return re.search(pattern, text) is not None


# --- licence ---------------------------------------------------------------

_IN_PROCESS = (
    r"\b(tramite|tramitando|sacando|sacandome|in process|getting (it|one|my)|applying for|"
    r"sacarme|sacar|learner|extranjer\w*|otro pais|foreign|abroad|"
    r"being processed|is processing|in the process|waiting (for|on)|applied for|have applied|"
    r"going to get|about to get|renew\w*|renovando|renovar|en proceso|esperando|pendiente)\b"
)
# A licence that was lost, taken or has run out is not a plain yes and not a plain no: the
# candidate is asked whether they hold a valid one now.
_LOST = (
    r"\b(lost|suspended|revoked|expired|taken away|banned|perdi|perdido|retiraron|retirado|"
    r"caducado|caduco|suspendido|me quitaron)\b"
)
_UNSURE = (
    r"\b(no se|no estoy seguro|no estoy segura|not sure|dont know|no idea|quizas|maybe|tal vez)\b"
)
_VEHICLE = (
    r"\b(moto|motocicleta|scooter|coche|auto|carro|car|motorcycle|motorbike|bike|bici|"
    r"bicicleta|furgoneta|van)\b"
)
_NEGATION = (
    r"(\bno (tengo|tiene|lo tengo|poseo|cuento|dispongo|he tenido|he sacado)\b"
    r"|\bsin (carnet|carne|licencia|permiso|papeles)\b"
    r"|\bno (licence|license|carnet|licencia|permiso)\b"
    r"|\b(dont|do not|havent|have not|never) (have|had|got)\b)"
)  # "sin problema" or "no hay problema" is not a negation of the licence
# A plain "no" only answers the question when it opens the whole answer ("no, no tengo").
_OPENING_NO = r"^(no|nope|nel|nunca)\b"
_AFFIRMATIVE = (
    r"\b(si|yes|yeah|yep|sip|tengo|claro|por supuesto|of course|i have|have one|vigente|valid)\b"
)


_AFFIRMS_LICENCE = re.compile(r"\b(carnet|carne|licencia|permiso|licence|license)\b")
_CLAUSE_BREAK = re.compile(r"[.;,!?]| pero | but | aunque | y | and ", re.IGNORECASE)


def licence(raw: str) -> Result:
    n = normalise(raw)
    if _has(_IN_PROCESS, n):
        return Result(Outcome.LICENCE_IN_PROCESS)
    if _has(_UNSURE, n):
        return Result(Outcome.UNREADABLE_LICENCE)
    if _has(_LOST, n):
        return Result(Outcome.AMBIGUOUS_LICENCE)
    # Clause by clause: "sí, tengo carnet, pero no tengo moto" says yes about the licence and
    # no about a vehicle, and must not be read as a refusal or as ambiguous.
    # Split before normalising, which would strip the commas and full stops that separate them.
    clauses = [normalise(c) for c in _CLAUSE_BREAK.split(raw.lower()) if c and c.strip()]

    def denies(index: int, clause: str) -> bool:
        return _has(_NEGATION, clause) or (index == 0 and _has(_OPENING_NO, clause))

    negated = [c for i, c in enumerate(clauses) if denies(i, c)]
    affirms = any(_AFFIRMS_LICENCE.search(c) and not denies(i, c) for i, c in enumerate(clauses))
    licence_denied = any(not _has(_VEHICLE, c) for c in negated)
    if affirms and not licence_denied:
        return Result(Outcome.OK, True)
    if negated:
        # "I have a motorbike but no licence": we cannot tell which vehicle the licence is for,
        # and a recruiter should not learn that by reading a transcript.
        if _has(_VEHICLE, n):
            return Result(Outcome.AMBIGUOUS_LICENCE)
        return Result(Outcome.LICENCE_NO, False)
    if _has(_AFFIRMATIVE, n):
        return Result(Outcome.OK, True)
    return Result(Outcome.UNREADABLE_LICENCE)


# --- city ------------------------------------------------------------------

_CITY_PREFIX = re.compile(
    r"^(vivo en|vivo por|soy de|estoy en|resido en|mi ciudad es|la ciudad es|"
    r"i live in|i\'m in|im in|i\'m from|im from|i am in|my city is|from|en|in)\s+"
)
# The same prefixes on the original text, so the city keeps its accents and capitals.
_CITY_PREFIX_RAW = re.compile(
    r"^\s*(vivo en|vivo por|soy de|estoy en|resido en|mi ciudad es|la ciudad es|"
    r"i live in|i[\'’]m in|i[\'’]m from|i am in|my city is|from|en|in)\s+",
    re.IGNORECASE,
)
# Phrases that are an answer to something else, never a place.
_NOT_A_PLACE = r"\b(igual|importa|cualquiera|whatever|matter|idk)\b"
_NOT_A_CITY = {"si", "no", "yes", "ok", "hola", "hello", "hi", "vale", "nope", "sip"}


def city(raw: str, *, confident: bool = True) -> Result:
    """`confident` is the model's own certainty that the text names a place."""
    n = _CITY_PREFIX.sub("", normalise(raw))
    if not _has(r"[a-z]{3}", n) or n in _NOT_A_CITY or _has(_UNSURE, n) or _has(_NOT_A_PLACE, n):
        return Result(Outcome.UNREADABLE_CITY)
    if n in LOOKUP:
        return Result(Outcome.OK, LOOKUP[n].name)
    # A service city inside a longer phrase ("madrid capital", "cerca de madrid"), or a
    # near-miss spelling ("madird"): we think we know, so we confirm instead of storing.
    for key, area in LOOKUP.items():
        if len(key) >= 5 and _has(rf"\b{re.escape(key)}\b", n):
            return Result(Outcome.FUZZY_CITY, area.name)
    close = get_close_matches(n, list(LOOKUP), n=1, cutoff=0.8)
    if close:
        return Result(Outcome.FUZZY_CITY, LOOKUP[close[0]].name)
    if not confident:
        return Result(Outcome.UNREADABLE_CITY)
    return Result(
        Outcome.NOT_IN_SERVICE_AREA, _CITY_PREFIX_RAW.sub("", raw.strip()).strip(" .,!").title()
    )


_COUNTRY_WORD = {"es": r"\b(espana|spain)\b", "mx": r"\b(mexico|mx)\b"}
_ANY_COUNTRY = r"\b(espana|spain|mexico|mx)\b"
_COUNTRY_NAME: dict[Market, dict[Lang, str]] = {
    "es": {"es": "España", "en": "Spain"},
    "mx": {"es": "México", "en": "Mexico"},
}


def for_market(result: Result, said: str, market: Market | None) -> Result:
    """A service city that belongs to the other market than this chat is confirmed, not stored.

    "Guadalajara" in a Spain chat may be the one in Mexico (ours) or the one in Spain (not ours).
    If they name a country, believe it: the chat's own country means a city we do not serve there,
    the city's own country means it is theirs. Otherwise ask once which one they mean.
    """
    if market is None:
        return result
    n = normalise(said)
    if result.outcome is Outcome.FUZZY_CITY and _has(_ANY_COUNTRY, n):
        # "Guadalajara, México" reads as a near-miss only because of the country; without it,
        # is it exactly a service city?
        bare = city(re.sub(_ANY_COUNTRY, " ", n))
        if bare.outcome is Outcome.OK:
            result = bare
    if result.outcome is not Outcome.OK or not isinstance(result.value, str):
        return result
    area = LOOKUP.get(normalise(result.value))
    if area is None or area.market == market:
        return result
    if _has(_COUNTRY_WORD[area.market], n):
        return result
    if _has(_COUNTRY_WORD[market], n):
        return Result(Outcome.NOT_IN_SERVICE_AREA, f"{area.name}, {_COUNTRY_NAME[market]['en']}")
    return Result(Outcome.FUZZY_CITY, area.name)


def city_label(name: str, market: Market | None, lang: Lang) -> str:
    """The city as we say it to the candidate: with its country when it is not this chat's."""
    area = LOOKUP.get(normalise(name))
    if market is None or area is None or area.market == market:
        return name
    return f"{name}, {_COUNTRY_NAME[area.market][lang]}"


def city_note(name: str, market: Market | None) -> str | None:
    """For the recruiter: a city confirmed in the other market's chat."""
    area = LOOKUP.get(normalise(name))
    if market is None or area is None or area.market == market:
        return None
    there, here = _COUNTRY_NAME[area.market]["en"], _COUNTRY_NAME[market]["en"]
    return f"confirmed as {name}, {there} (the chat was for {here})"


# --- availability and schedule ---------------------------------------------

_FULL = r"(tiempo completo|jornada completa|full ?time|completa|all day)"
_PART = r"(medio tiempo|media jornada|part ?time|parcial|half ?time)"
_WEEKEND = r"(fin(es)? de semana|findes?|weekends?|sabados?|domingos?|saturdays?|sundays?)"


_NEG_LEAD = (
    r"(?:no|not|ni|sin|nunca)\s+"
    r"(?:(?:puedo|trabajo|quiero|prefiero|can|want to|work)\s+)?"
    r"(?:(?:por|en|on|in)\s+)?(?:(?:los|las|el|la|the|a)\s+)?"
)


def _present(marker: str, n: str) -> bool:
    """The marker appears and is not negated ("no tiempo completo", "not weekends")."""
    return _has(marker, re.sub(rf"\b{_NEG_LEAD}(?:{marker})", " ", n))


def availability(raw: str) -> Result:
    n = normalise(raw)
    full, part, weekend = _present(_FULL, n), _present(_PART, n), _present(_WEEKEND, n)
    if (full and part) or not (full or part or weekend):
        return Result(Outcome.AMBIGUOUS_AVAILABILITY)
    found: list[JsonValue] = [
        name
        for name, hit in (("full_time", full), ("part_time", part), ("weekends", weekend))
        if hit
    ]
    return Result(Outcome.OK, found)


_FLEXIBLE = (
    r"\b(flexible|cualquiera|cualquier|da igual|indiferente|any ?time|whenever|no preference|any)\b"
)
_PERIODS = {
    "morning": r"\b(manana|mananas|morning|mornings|temprano|early)\b",
    "afternoon": r"\b(tarde|tardes|afternoon|afternoons)\b",
    "evening": r"\b(noche|noches|evening|evenings|night|nights|nocturno)\b",
}


def schedule(raw: str) -> Result:
    n = normalise(raw)
    if _has(_FLEXIBLE, n):
        return Result(Outcome.OK, "flexible")
    hits = [name for name, pattern in _PERIODS.items() if _present(pattern, n)]
    if len(hits) == 1:
        return Result(Outcome.OK, hits[0])
    # Two periods is not "flexible": the field holds one value, so we ask which.
    return Result(Outcome.AMBIGUOUS_SCHEDULE)


# --- experience ------------------------------------------------------------

_NUMBER_WORDS = {
    "cero": 0, "zero": 0,
    "un": 1, "uno": 1, "una": 1, "one": 1,
    "dos": 2, "two": 2,
    "tres": 3, "three": 3,
    "cuatro": 4, "four": 4,
    "cinco": 5, "five": 5,
    "seis": 6, "six": 6,
    "siete": 7, "seven": 7,
    "ocho": 8, "eight": 8,
    "nueve": 9, "nine": 9,
    "diez": 10, "ten": 10,
    "once": 11, "eleven": 11,
    "doce": 12, "twelve": 12,
    "quince": 15, "fifteen": 15,
    "veinte": 20, "twenty": 20,
}  # fmt: skip
_NO_EXPERIENCE = (
    r"\b(ninguna|ninguno|nada|none|never|nunca|sin experiencia|no experience|"
    r"no tengo experiencia|no tengo ninguna|no he (trabajado|repartido|hecho)|"
    r"never (worked|done)|primera vez|first time)\b"
)


def experience_years(raw: str) -> Result:
    n = normalise(raw)
    if n in {"no", "nope"} or _has(_NO_EXPERIENCE, n):
        return Result(Outcome.OK, 0)
    if re.search(
        r"(^|\s)-\s*\d", raw
    ):  # normalise() drops the sign; a negative is not a number of years
        return Result(Outcome.INVALID_EXPERIENCE)
    match = re.search(r"(\d+)(?:[.,]\d+)?\s*(meses|months?|mos)?", n)
    if match:
        number, is_months = int(match.group(1)), match.group(2) is not None
        if is_months:  # "6 meses" is under a year: 0 years, with the detail kept
            return Result(Outcome.OK, number // 12, note=f"{number} months")
    else:
        word = next((t for t in n.split() if t in _NUMBER_WORDS), None)
        if word is None:
            return Result(Outcome.INVALID_EXPERIENCE)
        number = _NUMBER_WORDS[word]
        if _has(rf"\b{word}\s+(meses|months?|mos)\b", n):  # "six months", "seis meses"
            return Result(Outcome.OK, number // 12, note=f"{number} months")
    if not 0 <= number <= MAX_YEARS:
        return Result(Outcome.INVALID_EXPERIENCE)
    return Result(Outcome.OK, number)


_PLATFORMS = {
    "Glovo": r"glovo",
    "Uber Eats": r"uber ?eats?|uber",
    "Just Eat": r"just ?eat",
    "Deliveroo": r"deliveroo",
    "Rappi": r"rappi",
    "DiDi Food": r"didi( food)?",
    "Stuart": r"stuart",
}


_NONE_CUES = re.compile(
    r"\b(no|nunca|jamas|ninguna|ninguno|nada|sin|cero|never|none|nothing|zero|nope|not|"
    r"havent|hasnt|hadnt|dont|didnt|doesnt|wont|cant)\b|primera vez|first time"
)


def says_none(text: str) -> bool:
    """Does the candidate's wording say there is nothing ("no previous experience", "I haven't
    worked delivery before", "nunca he repartido")? A broad cue check, not a list of phrases:
    it only has to separate "nothing" from an answer that merely states a number or a name."""
    return _NONE_CUES.search(normalise(text)) is not None


def experience_platform(raw: str) -> Result:
    n = normalise(raw)
    if n in {"no", "nope"} or _has(_NO_EXPERIENCE, n):
        return Result(Outcome.OK, None)
    found = [name for name, pattern in _PLATFORMS.items() if _has(rf"\b({pattern})\b", n)]
    if found:
        return Result(Outcome.OK, ", ".join(found))
    if _has(r"[a-z]{2}", n):  # an unknown platform is still an answer ("other")
        return Result(Outcome.OK, raw.strip(), note="other platform")
    return Result(Outcome.INVALID_EXPERIENCE)


# --- start date ------------------------------------------------------------

_WEEKDAYS = {
    "lunes": 0, "monday": 0, "martes": 1, "tuesday": 1,
    "miercoles": 2, "wednesday": 2, "jueves": 3, "thursday": 3,
    "viernes": 4, "friday": 4, "sabado": 5, "saturday": 5,
    "domingo": 6, "sunday": 6,
}  # fmt: skip
_MONTHS = {
    "enero": 1, "january": 1, "jan": 1, "febrero": 2, "february": 2, "feb": 2,
    "marzo": 3, "march": 3, "mar": 3, "abril": 4, "april": 4, "apr": 4,
    "mayo": 5, "may": 5, "junio": 6, "june": 6, "jun": 6,
    "julio": 7, "july": 7, "jul": 7, "agosto": 8, "august": 8, "aug": 8,
    "septiembre": 9, "setiembre": 9, "september": 9, "sep": 9,
    "octubre": 10, "october": 10, "oct": 10, "noviembre": 11, "november": 11, "nov": 11,
    "diciembre": 12, "december": 12, "dec": 12,
}  # fmt: skip
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_NOW = (
    r"\b(hoy|today|ya|ahora|ahorita|now|inmediat\w*|immediately|asap|cuanto antes|right away|"
    r"as soon as possible|as soon as i can)\b"
)
_TOMORROW = r"\b(manana|tomorrow)\b"
_PAST = r"\b(ayer|yesterday)\b"
_NEXT_WEEK = r"\b(next week|semana que viene|proxima semana|semana proxima)\b"
_NEXT_MONTH = r"\b(next month|mes que viene|proximo mes|mes proximo)\b"


def _next_weekday(today: date, weekday: int) -> date:
    return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)


def _parse_date(n: str, today: date) -> date | None:
    """A date from a normalised phrase, or None. May return a past date."""
    if _has(_PAST, n):
        return today - timedelta(days=1)
    if _has(_NEXT_WEEK, n):
        return _next_weekday(today, 0)
    if _has(_NEXT_MONTH, n):
        return (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    if m := re.search(r"\b(?:en|in|dentro de)\s+(\d+|[a-z]+)\s+(dias?|days?|semanas?|weeks?)\b", n):
        count = int(m.group(1)) if m.group(1).isdigit() else _NUMBER_WORDS.get(m.group(1))
        if count is not None:
            return today + timedelta(days=count * (7 if m.group(2)[0] in "sw" else 1))
    if m := re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", n):
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    # Day first: Spain and Mexico both write 3/12 as 3 December.
    if m := re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", n):
        year = int(m.group(3)) if m.group(3) else None
        return _with_year(int(m.group(1)), int(m.group(2)), year, today)
    if m := re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:de\s+)?({_MONTH})\b", n):
        return _with_year(int(m.group(1)), _MONTHS[m.group(2)], None, today)
    if m := re.search(rf"\b({_MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", n):
        return _with_year(int(m.group(2)), _MONTHS[m.group(1)], None, today)
    for word, weekday in _WEEKDAYS.items():
        if _has(rf"\b{word}\b", n):
            return _next_weekday(today, weekday)
    # Last, because "el lunes por la mañana" contains "mañana" but means Monday.
    if _has(_TOMORROW, n):
        return today + timedelta(days=1)
    # Last of all: "ya el viernes" means Friday, so "ya" only counts when nothing else is named.
    if _has(_NOW, n):
        return today
    return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _with_year(day: int, month: int, year: int | None, today: date) -> date | None:
    if year is not None:
        return _safe_date(year + 2000 if year < 100 else year, month, day)
    this_year = _safe_date(today.year, month, day)
    if this_year is None or this_year >= today:
        return this_year
    # No year given and the date has gone by. Within the last couple of months we
    # assume they meant something that already passed and ask again; longer ago we
    # assume next year ("1 de enero", said in December).
    if (today - this_year).days <= FAR_OUT_DAYS:
        return this_year
    return _safe_date(today.year + 1, month, day)


def start_date(raw: str, *, today: date) -> Result:
    found = _parse_date(normalise(raw), today)
    if found is None:
        return Result(Outcome.INVALID_START_DATE)
    if found < today:
        return Result(Outcome.DATE_IN_PAST)
    if (found - today).days > FAR_OUT_DAYS:
        return Result(Outcome.DATE_FAR_OUT, found.isoformat(), note="start date over 60 days out")
    return Result(Outcome.OK, found.isoformat())


# --- name ------------------------------------------------------------------

_NAME_PREFIX = re.compile(
    r"^(me llamo|mi nombre es|me dicen|me llaman|soy|my name is|my name['’]s|i['’]?m|i am|"
    r"it['’]?s|this is|call me|name is)\s+",
    re.IGNORECASE,
)
_NOT_A_NAME = {
    "hola", "hello", "hi", "hey", "buenas", "buenos", "dias", "tardes", "noches",
    "si", "yes", "no", "ok", "vale", "gracias", "thanks", "thank", "you",
}  # fmt: skip


# Declining to give a name is an answer, but not a name. Found by the CI smoke: "no quiero dar mi
# nombre" was stored as the name "No Quiero Dar Mi Nombre" and the applicant qualified.
_NAME_REFUSAL = re.compile(
    r"\b(no (quiero|puedo|voy a|te lo|se lo|lo (digo|doy)|digo|doy|tengo nombre|gracias)|"
    r"prefiero no|mejor no|sin nombre|anonim[oa]|paso de|no comment|no name|"
    r"(i )?(do not|dont|wont|will not|cannot|cant) (want|say|give|share|tell)|"
    r"(id )?(rather|prefer) not|not telling|none of your|anonymous)\b"
)


def name(raw: str) -> Result:
    cleaned = re.sub(r"\s+", " ", raw.strip())
    cleaned = _NAME_PREFIX.sub("", cleaned).strip(" .,!")
    if _NAME_REFUSAL.search(normalise(cleaned)):
        return Result(Outcome.INVALID_NAME)
    tokens = normalise(cleaned).split()
    letters = sum(c.isalpha() for c in cleaned)
    if (
        letters < 2
        or len(cleaned) > 80
        or any(c.isdigit() for c in cleaned)
        or not tokens
        or all(t in _NOT_A_NAME for t in tokens)
    ):
        return Result(Outcome.INVALID_NAME)
    if cleaned.islower() or cleaned.isupper():
        cleaned = cleaned.title()
    return Result(Outcome.OK, cleaned)


# --- dispatch --------------------------------------------------------------


def validate(
    field: Field,
    raw: str,
    *,
    today: date,
    confident: bool = True,
    market: Market | None = None,
) -> Result:
    match field:
        case Field.LICENCE:
            return licence(raw)
        case Field.CITY:
            return for_market(city(raw, confident=confident), raw, market)
        case Field.AVAILABILITY:
            return availability(raw)
        case Field.SCHEDULE:
            return schedule(raw)
        case Field.EXPERIENCE_YEARS:
            return experience_years(raw)
        case Field.EXPERIENCE_PLATFORM:
            return experience_platform(raw)
        case Field.START_DATE:
            return start_date(raw, today=today)
        case Field.NAME:
            return name(raw)
