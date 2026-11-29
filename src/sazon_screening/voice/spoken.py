"""What the read-back sounds like. The written one is a list ("driver's licence: yes; city: ...") and
read aloud it sounds like a form. This says the same things as sentences, with every answer in it.

Kept out of `core`: the transcript still stores the written read-back, and only the voice reads
this one. It takes the stored answers, so it can never say something that was not recorded.
"""

from datetime import date

from sazon_screening.core.lines import vocab
from sazon_screening.core.models import Field, FieldStatus, FieldValue, Lang, Market
from sazon_screening.core.validation import city_label

_WEEKDAYS: dict[Lang, list[str]] = {
    "en": ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
    "es": ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"],
}
_MONTHS: dict[Lang, list[str]] = {
    "en": [
        "January", "February", "March", "April", "May", "June", "July", "August",
        "September", "October", "November", "December",
    ],
    "es": [
        "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
        "septiembre", "octubre", "noviembre", "diciembre",
    ],
}  # fmt: skip

_AVAILABILITY: dict[Lang, dict[str, str]] = {
    "en": {"full_time": "full-time", "part_time": "part-time", "weekends": "on weekends"},
    "es": {"full_time": "a tiempo completo", "part_time": "a medio tiempo", "weekends": "los fines de semana"},
}  # fmt: skip
_SCHEDULE: dict[Lang, dict[str, str]] = {
    "en": {
        "morning": "in the mornings", "afternoon": "in the afternoons",
        "evening": "in the evenings", "flexible": "at flexible hours",
    },
    "es": {
        "morning": "por las mañanas", "afternoon": "por las tardes",
        "evening": "por las noches", "flexible": "con horario flexible",
    },
}  # fmt: skip

_TEXT: dict[Lang, dict[str, str]] = {
    "en": {
        "intro": "Let me check I've got everything right.",
        "licence_yes": "You have a driver's licence",
        "licence_no": "You don't have a driver's licence",
        "city": "you live in {city}",
        "available": "You're available {when}",
        "exp_none": "You have no delivery experience",
        "exp_one": "You have one year of delivery experience",
        "exp_many": "You have {n} years of delivery experience",
        "platform": "with {platform}",
        "start": "you can start on {day}",
        "name": "And your name is {name}.",
        "approx": "You said {raw}, which I've noted as around {day}; the recruiter will confirm the exact day.",
        "review": "I couldn't match your {label} to our options, so I've noted what you said, {raw}, for the recruiter.",
        "outro": "Is all of that correct?",
        "and": " and ",
        "and_more": ", and ",
        "labels": "availability|schedule|experience|start date|city",
    },
    "es": {
        "intro": "A ver si lo tengo todo bien.",
        "licence_yes": "Tienes carnet de conducir",
        "licence_no": "No tienes carnet de conducir",
        "city": "vives en {city}",
        "available": "Puedes trabajar {when}",
        "exp_none": "No tienes experiencia repartiendo",
        "exp_one": "Tienes un año de experiencia repartiendo",
        "exp_many": "Tienes {n} años de experiencia repartiendo",
        "platform": "con {platform}",
        "start": "puedes empezar el {day}",
        "name": "Y te llamas {name}.",
        "approx": "Dijiste {raw}, que he apuntado como alrededor del {day}; el reclutador confirmará el día exacto.",
        "review": "No he podido encajar tu {label} en nuestras opciones, así que he apuntado lo que dijiste, {raw}, para el reclutador.",
        "outro": "¿Es todo correcto?",
        "and": " y ",
        "and_more": " y ",
        "labels": "disponibilidad|horario|experiencia|fecha de inicio|ciudad",
    },
}  # fmt: skip
_LABEL_INDEX = {
    Field.AVAILABILITY: 0,
    Field.SCHEDULE: 1,
    Field.EXPERIENCE_YEARS: 2,
    Field.EXPERIENCE_PLATFORM: 2,
    Field.START_DATE: 3,
    Field.CITY: 4,
}


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def _day(iso: str, lang: Lang) -> str:
    d = date.fromisoformat(iso)
    weekday, month = _WEEKDAYS[lang][d.weekday()], _MONTHS[lang][d.month - 1]
    return (
        f"{weekday}, {month} {_ordinal(d.day)}" if lang == "en" else f"{weekday} {d.day} de {month}"
    )


def _joined(parts: list[str], lang: Lang) -> str:
    return _TEXT[lang]["and"].join(parts)


def _label(field: Field, lang: Lang) -> str:
    return _TEXT[lang]["labels"].split("|")[_LABEL_INDEX.get(field, 4)]


def spoken_readback(
    fields: dict[Field, FieldValue], lang: Lang, market: Market | None = None
) -> str:
    """Every answer on record, as a few sentences a person would say."""
    t = _TEXT[lang]
    reviewed = {f: v for f, v in fields.items() if v.status is FieldStatus.NEEDS_REVIEW}
    ok = {f: v for f, v in fields.items() if f not in reviewed}
    sentences = [t["intro"]]

    first: list[str] = []
    licence = ok.get(Field.LICENCE)
    if licence is not None:
        first.append(t["licence_yes"] if licence.value else t["licence_no"])
    city = ok.get(Field.CITY)
    if city is not None:
        city_part = t["city"].format(city=city_label(str(city.value), market, lang))
        first.append(city_part if first else city_part.capitalize())
    if first:
        sentences.append(_joined(first, lang) + ".")

    availability = ok.get(Field.AVAILABILITY)
    schedule = ok.get(Field.SCHEDULE)
    when: list[str] = []
    if availability is not None and isinstance(availability.value, list):
        when.append(
            _joined([_AVAILABILITY[lang].get(str(v), str(v)) for v in availability.value], lang)
        )
    if schedule is not None:
        when.append(_SCHEDULE[lang].get(str(schedule.value), str(schedule.value)))
    if when:
        sentences.append(t["available"].format(when=", ".join(when)) + ".")

    years = ok.get(Field.EXPERIENCE_YEARS)
    platform = ok.get(Field.EXPERIENCE_PLATFORM)
    third: list[str] = []
    if years is not None:
        n = int(years.value) if isinstance(years.value, int | float | str) else 0
        experience = (
            t["exp_none"] if n == 0 else t["exp_one"] if n == 1 else t["exp_many"].format(n=n)
        )
        if n > 0 and platform is not None and platform.value:
            experience += ", " + t["platform"].format(platform=platform.value)
        third.append(experience)
    start = ok.get(Field.START_DATE)
    approximate = ""
    if start is not None:
        day = _day(str(start.value), lang)
        if start.note and start.note.startswith("approximate"):
            approximate = t["approx"].format(raw=start.raw, day=day)
        else:
            third.append(t["start"].format(day=day))
    if third:
        sentences.append(t["and_more"].join(third) + ".")
    if approximate:
        sentences.append(approximate)

    name = ok.get(Field.NAME)
    if name is not None:
        sentences.append(t["name"].format(name=name.value))
    for field, item in reviewed.items():
        sentences.append(t["review"].format(label=_label(field, lang), raw=f"“{item.raw}”"))
    sentences.append(t["outro"])
    return vocab(" ".join(sentences), lang, market)


# Said by the worker itself, not by a turn: they are about the call, not the application, so they
# are not saved as messages. Each says what happens next so nobody is left wondering.
CALL_LINES: dict[Lang, dict[str, str]] = {
    "en": {
        "still_there": "Are you still there? Take your time, I'm listening.",
        "silent_goodbye": "I can't hear you, so I'll end the call here. You can carry on in writing on this page, where we left off.",
        "time_limit": "We've reached the time limit for a call. You can carry on in writing on this page, right where we left off.",
    },
    "es": {
        "still_there": "¿Sigues ahí? Tómate tu tiempo, te escucho.",
        "silent_goodbye": "No te oigo, así que termino la llamada aquí. Puedes seguir por escrito en esta página, donde lo dejamos.",
        "time_limit": "Hemos llegado al tiempo máximo de una llamada. Puedes seguir por escrito en esta página, justo donde lo dejamos.",
    },
}  # fmt: skip


# A change of language is a handoff. The current voice says "out" in its own language; the new
# voice says "in" in the new one, which doubles as the question whether to carry on in it.
# "trouble" is the out line when the caller was not being understood, "decline" the out line of the
# new voice when they did not want the change, and "back" the old voice's first words on returning.
HANDOFF: dict[Lang, dict[str, str]] = {
    "en": {
        "out": "Sure. Let me pass you to my English-speaking colleague.",
        "trouble": "I'm sorry, I'm having trouble understanding you. Let me pass you to my English-speaking colleague.",
        "in": "Hi, I'm Grupo Sazón's automated assistant. Shall we continue in English?",
        "decline": "No problem, let's carry on in English.",
        "back": "Sorry for the mix-up.",
    },
    "es": {
        "out": "Claro. Te paso con mi colega que habla español.",
        "trouble": "Perdona, no te estoy entendiendo bien. Te paso con mi colega que habla español.",
        "in": "Hola, soy el asistente automático de Grupo Sazón. ¿Seguimos en español?",
        "decline": "Sin problema, seguimos en español.",
        "back": "Perdona la confusión.",
    },
}
