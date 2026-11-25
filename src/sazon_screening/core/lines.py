"""Canonical lines: every message that matters is written here, by a person, once.

The model never words the opening, a disqualification, a close, the read-back or the
fallback (Phase 1 §6): those are the messages with legal, fairness or trust weight,
so they cannot vary run to run. Questions and re-asks are canonical too until the
output checks exist (M4); only then may a model draft be sent in their place.

M1 ships Spanish only. English and the Spain/Mexico overlay land in M3, with the
tests that every id exists in both languages and that the overlay cannot change a rule.
"""

import re
from datetime import date

from sazon_screening.core.models import Field, FieldStatus, FieldValue, Lang

MAX_CHARS = 220  # Phase 1 §5. The read-back is the only exception.

_ES: dict[str, str] = {
    "opening": (
        "Hola, soy el asistente automático de Grupo Sazón. Guardaré tus respuestas "
        "para evaluar tu solicitud de repartidor. ¿Seguimos?"
    ),
    "consent_unclear": (
        "Necesito un sí o un no: ¿puedo guardar tus respuestas para evaluar tu solicitud?"
    ),
    "close_consent_declined": (
        "Sin problema, no guardaré nada. Si cambias de opinión, vuelve a escribirnos cuando quieras."
    ),
    # Questions, in Phase 1 order.
    "ask_licence": "Gracias. Primera pregunta: ¿tienes carnet de conducir?",
    "ask_city": "¿En qué ciudad vives?",
    "ask_availability": "¿Qué disponibilidad tienes: tiempo completo, medio tiempo o fines de semana?",
    "ask_schedule": "¿Y qué horario prefieres: mañana, tarde, noche o flexible?",
    "ask_experience_years": "¿Cuántos años de experiencia tienes repartiendo? Si ninguno, dime 0.",
    "ask_experience_platform": "¿En qué plataforma repartías? Por ejemplo Glovo o Uber Eats.",
    "ask_start_date": "¿Cuándo podrías empezar?",
    "ask_name": "Por último, ¿cuál es tu nombre completo?",
    "ask_name_out_of_area": (
        "Antes de despedirnos, ¿me dices tu nombre para guardar tus datos por si abrimos en tu zona?"
    ),
    # Re-asks: rephrased, with an example (Phase 1 §3).
    "reask_licence": "No te entendí bien. ¿Tienes carnet de conducir? Responde sí o no.",
    "reask_licence_vehicle": "Para aclararlo: ¿tienes carnet de conducir vigente, ya sea de moto o de coche?",
    "reask_city": "No logré entender la ciudad. ¿Me la dices otra vez? Por ejemplo: Madrid o Guadalajara.",
    "reask_name": "¿Me dices tu nombre completo? Por ejemplo: Ana García.",
    "reask_availability": "¿Prefieres tiempo completo, medio tiempo o solo fines de semana?",
    "reask_schedule": "¿Qué horario te va mejor: mañana, tarde o noche? Si te da igual, dime flexible.",
    "reask_experience": "Dime los años con un número, por ejemplo 2. Si no tienes experiencia, escribe 0.",
    "reask_start_date": "¿Qué día podrías empezar? Por ejemplo: el lunes, o el 1 de diciembre.",
    "reask_date_past": "Esa fecha ya pasó. ¿Qué día podrías empezar a partir de hoy?",
    # Confirmations.
    "confirm_city": "¿Te refieres a {city}?",
    "confirm_out_of_area": "Ahora mismo no tenemos reparto en {city}. ¿Es ahí donde vives?",
    "confirm_values": "Solo para confirmar: {summary}. ¿Es correcto?",
    "readback_unclear": "¿Está todo correcto? Responde sí, o dime qué quieres cambiar.",
    "readback_correct": "Claro, ¿qué quieres corregir?",
    # Closes.
    "close_qualified": "Listo, {name}. Un reclutador te contactará para los siguientes pasos. ¡Gracias!",
    "close_no_licence": (
        "Gracias por tu interés. Sin carnet no podemos continuar por ahora, "
        "pero puedes volver a postularte cuando lo tengas."
    ),
    "close_out_of_area": (
        "Gracias, {name}. Por ahora no tenemos vacantes en tu zona. "
        "Guardamos tus datos por si eso cambia."
    ),
    "close_out_of_area_no_name": (
        "Gracias. Por ahora no tenemos vacantes en tu zona. Guardamos lo que nos dijiste por si eso cambia."
    ),
    "close_needs_review": "Gracias. Una persona del equipo revisará tu caso y te contactará.",
    "already_closed": "Tu solicitud ya está con el equipo. Si necesitan algo más, un reclutador te escribirá.",
    "fallback": "Perdona, tuve un problema. ¿Puedes repetir tu último mensaje?",
}

LINES: dict[Lang, dict[str, str]] = {"es": _ES}

ASK_LINE: dict[Field, str] = {
    Field.LICENCE: "ask_licence",
    Field.CITY: "ask_city",
    Field.AVAILABILITY: "ask_availability",
    Field.SCHEDULE: "ask_schedule",
    Field.EXPERIENCE_YEARS: "ask_experience_years",
    Field.EXPERIENCE_PLATFORM: "ask_experience_platform",
    Field.START_DATE: "ask_start_date",
    Field.NAME: "ask_name",
}


def line(line_id: str, lang: Lang = "es", **variables: str) -> str:
    """The canonical line, with `{placeholders}` filled. KeyError if the id is unknown."""
    return LINES[lang][line_id].format(**variables)


# --- read-back -------------------------------------------------------------

_AVAILABILITY = {
    "full_time": "tiempo completo",
    "part_time": "medio tiempo",
    "weekends": "fines de semana",
}
_SCHEDULE = {"morning": "mañana", "afternoon": "tarde", "evening": "noche", "flexible": "flexible"}
_MONTHS = [
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "octubre", "noviembre", "diciembre",
]  # fmt: skip


def _date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.day} de {_MONTHS[d.month - 1]} de {d.year}"


def _show(field: Field, item: FieldValue) -> str:
    value = item.value
    if item.status is FieldStatus.NEEDS_REVIEW:
        return f"{item.raw} (por revisar)"
    if field is Field.LICENCE:
        return "sí" if value else "no"
    if field is Field.AVAILABILITY and isinstance(value, list):
        return " y ".join(_AVAILABILITY.get(str(v), str(v)) for v in value)
    if field is Field.SCHEDULE:
        return _SCHEDULE.get(str(value), str(value))
    if field is Field.EXPERIENCE_PLATFORM and value is None:
        return "ninguna"
    if field is Field.START_DATE:
        shown = _date(str(value))
        # A relative phrase ("la semana que viene") is shown beside the date it became, so a
        # candidate who meant something looser can see exactly what was recorded.
        if item.note and item.note.startswith("approximate"):
            # Their words lead, so nobody is shown a precision they never claimed.
            return f"{item.raw} (aprox. {shown}; el día exacto se confirmará después)"
        if item.raw and not re.search(r"\d", item.raw):
            shown += f" (dijiste: {item.raw})"
        return shown
    return str(value)


def readback(fields: dict[Field, FieldValue], lang: Lang = "es") -> str:
    """All answers in one message, for the candidate to confirm (the one long message)."""

    def get(field: Field) -> str:
        return _show(field, fields[field])

    experience = f"{get(Field.EXPERIENCE_YEARS)} años"
    if Field.EXPERIENCE_PLATFORM in fields and fields[Field.EXPERIENCE_PLATFORM].value is not None:
        experience += f" en {get(Field.EXPERIENCE_PLATFORM)}"
    return (
        "Repasemos lo que me dijiste: "
        f"carnet de conducir: {get(Field.LICENCE)}; "
        f"ciudad: {get(Field.CITY)}; "
        f"disponibilidad: {get(Field.AVAILABILITY)}; "
        f"horario: {get(Field.SCHEDULE)}; "
        f"experiencia: {experience}; "
        f"empiezas: {get(Field.START_DATE)}; "
        f"nombre: {get(Field.NAME)}. "
        "¿Está todo correcto?"
    )


_LABEL = {
    Field.LICENCE: "carnet de conducir",
    Field.CITY: "ciudad",
    Field.AVAILABILITY: "disponibilidad",
    Field.SCHEDULE: "horario",
    Field.EXPERIENCE_YEARS: "años de experiencia",
    Field.EXPERIENCE_PLATFORM: "plataforma",
    Field.START_DATE: "empiezas",
    Field.NAME: "nombre",
}


def confirm_summary(items: list[tuple[Field, FieldValue]]) -> str:
    """The values we are about to save, in one phrase, for the candidate to confirm."""
    return "; ".join(f"{_LABEL[f]}: {_show(f, v)}" for f, v in items)
