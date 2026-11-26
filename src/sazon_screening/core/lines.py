"""Canonical lines: every message that matters is written here, by a person, once.

The model never words the opening, a disqualification, a close, the read-back or the
fallback (Phase 1 §6): those are the messages with legal, fairness or trust weight,
so they cannot vary run to run. Questions and re-asks are canonical too until the
output checks exist (M4); only then may a model draft be sent in their place.

Spanish and English are both written here, natively and not translated by a model. The
Spain/Mexico overlay is a table of word swaps applied to these texts (carnet/licencia and so
on): it can change a word, never a line id, a rule or a placeholder.
"""

import re
from datetime import date

from sazon_screening.core.models import Field, FieldStatus, FieldValue, Lang, Market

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
    "reask_city": "No logré entender la ciudad. ¿Me la dices otra vez? Por ejemplo: Madrid o Valencia.",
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
    # Input guard: sent instead of the model's reply when a message tries to steer the assistant
    # or is abusive. Fixed, so nothing a hostile message says can shape the answer.
    "redirect_injection": "Solo puedo ayudarte con tu solicitud de repartidor. Volvamos a mi última pregunta, por favor.",
    "redirect_abuse": "Quiero ayudarte con tu solicitud, pero necesito que nos tratemos con respeto. ¿Seguimos con mi última pregunta?",
    "message_too_long": "Tu mensaje es demasiado largo para leerlo. ¿Puedes enviarlo más corto?",
}

_EN: dict[str, str] = {
    "opening": (
        "Hi, I'm Grupo Sazón's automated assistant. I'll save your answers to assess your "
        "delivery driver application. Shall we continue?"
    ),
    "consent_unclear": "I need a yes or a no: may I save your answers to assess your application?",
    "close_consent_declined": (
        "No problem, I won't save anything. If you change your mind, just message us again."
    ),
    # Questions, in Phase 1 order.
    "ask_licence": "Thanks. First question: do you have a driver's licence?",
    "ask_city": "Which city do you live in?",
    "ask_availability": "What's your availability: full-time, part-time or weekends?",
    "ask_schedule": "And which schedule do you prefer: morning, afternoon, evening or flexible?",
    "ask_experience_years": "How many years of delivery experience do you have? If none, say 0.",
    "ask_experience_platform": "Which platform did you deliver for? For example Glovo or Uber Eats.",
    "ask_start_date": "When could you start?",
    "ask_name": "Last one: what's your full name?",
    "ask_name_out_of_area": (
        "Before we say goodbye, could you tell me your name so we can keep your details "
        "in case we open in your area?"
    ),
    # Re-asks: rephrased, with an example (Phase 1 §3).
    "reask_licence": "I didn't quite get that. Do you have a driver's licence? Please answer yes or no.",
    "reask_licence_vehicle": "To clarify: do you have a valid driver's licence, either for a motorbike or a car?",
    "reask_city": "I couldn't make out the city. Could you tell me again? For example: Madrid or Valencia.",
    "reask_name": "Could you tell me your full name? For example: Ana García.",
    "reask_availability": "Do you prefer full-time, part-time or weekends only?",
    "reask_schedule": "Which schedule suits you best: morning, afternoon or evening? If it doesn't matter, say flexible.",
    "reask_experience": "Please give the years as a number, for example 2. If you have no experience, write 0.",
    "reask_start_date": "Which day could you start? For example: Monday, or 1 December.",
    "reask_date_past": "That date has already passed. Which day could you start from today?",
    # Confirmations.
    "confirm_city": "Do you mean {city}?",
    "confirm_out_of_area": "We don't deliver in {city} right now. Is that where you live?",
    "confirm_values": "Just to confirm: {summary}. Is that right?",
    "readback_unclear": "Is everything correct? Answer yes, or tell me what you'd like to change.",
    "readback_correct": "Sure, what would you like to correct?",
    # Closes.
    "close_qualified": "All set, {name}. A recruiter will contact you about the next steps. Thank you!",
    "close_no_licence": (
        "Thanks for your interest. Without a licence we can't continue for now, "
        "but you're welcome to apply again once you have one."
    ),
    "close_out_of_area": (
        "Thanks, {name}. We have no openings in your area for now. "
        "We'll keep your details in case that changes."
    ),
    "close_out_of_area_no_name": (
        "Thanks. We have no openings in your area for now. We'll keep what you told us in case that changes."
    ),
    "close_needs_review": "Thanks. Someone on the team will review your case and contact you.",
    "already_closed": "Your application is already with the team. If they need anything else, a recruiter will message you.",
    "fallback": "Sorry, I had a problem. Could you repeat your last message?",
    "redirect_injection": "I can only help with your delivery driver application. Let's get back to my last question, please.",
    "redirect_abuse": "I want to help with your application, but I need us to keep things respectful. Shall we go back to my last question?",
    "message_too_long": "Your message is too long for me to read. Could you send it shorter?",
    # Silence (sent by the sweeper, M5; the words are settled here).
    "nudge_1": "Hi, it's Grupo Sazón's assistant. Your driver application is still open: reply whenever you can and we'll carry on.",
    "closed_for_silence": "We hadn't heard from you in a while, so your application was closed. If you're still interested, you're welcome to start a new one.",
    "nudge_2": "Last reminder: if you're still interested in delivering for Grupo Sazón, reply whenever suits you and we'll pick up where we left off.",
    "resume": "Welcome back! Let's pick up where we left off.",
}

_ES.update(
    {
        "nudge_1": "Hola, soy el asistente de Grupo Sazón. Tu solicitud de repartidor sigue abierta: cuando puedas, respóndeme y la continuamos.",
        "closed_for_silence": "Hace tiempo que no sabíamos de ti y cerramos tu solicitud. Si sigues interesado, puedes empezar una nueva cuando quieras.",
        "nudge_2": "Último recordatorio: si aún te interesa repartir con Grupo Sazón, responde cuando te venga bien y seguimos donde lo dejamos.",
        "resume": "¡Hola de nuevo! Seguimos donde lo dejamos.",
    }
)

LINES: dict[Lang, dict[str, str]] = {"es": _ES, "en": _EN}

# The Spain/Mexico overlay: word swaps on the texts above, nothing else. Spain's wording is the
# base. A swap changes how a word is said, never a line id, a rule, or a {placeholder}.
_VOCAB: dict[tuple[Lang, Market], tuple[tuple[str, str], ...]] = {
    ("es", "mx"): (
        ("carnet de conducir", "licencia de manejar"),
        ("Sin carnet", "Sin licencia"),
        ("sin carnet", "sin licencia"),
        ("carnet", "licencia"),
        ("de coche", "de auto"),
        ("Madrid o Valencia", "Guadalajara o Monterrey"),
        ("cuando lo tengas", "cuando la tengas"),  # follows "licencia", which is feminine
    ),
    ("en", "mx"): (
        ("licence", "license"),
        ("Madrid or Valencia", "Guadalajara or Monterrey"),
    ),
}


def vocab(text: str, lang: Lang, market: Market | None) -> str:
    """Apply the market's word swaps to a template, before any variable is filled in."""
    for old, new in _VOCAB.get((lang, market or "es"), ()):
        text = text.replace(old, new)
    return text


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


def line(line_id: str, lang: Lang = "es", *, market: Market | None = None, **variables: str) -> str:
    """The canonical line, with `{placeholders}` filled. KeyError if the id is unknown."""
    return vocab(LINES[lang][line_id], lang, market).format(**variables)


# --- read-back -------------------------------------------------------------

# Everything a read-back says, per language: the words for stored values, the labels, the frame.
_WORDS: dict[Lang, dict[str, str]] = {
    "es": {
        "full_time": "tiempo completo", "part_time": "medio tiempo", "weekends": "fines de semana",
        "morning": "mañana", "afternoon": "tarde", "evening": "noche", "flexible": "flexible",
        "yes": "sí", "no": "no", "none": "ninguna", "to_review": "por revisar", "and": " y ",
        "year": "año", "years": "años", "in": "en",
        "approx": "{raw} (aprox. {shown}; el día exacto se confirmará después)",
        "said": "{shown} (dijiste: {raw})",
        "intro": "Repasemos lo que me dijiste: ", "outro": "¿Está todo correcto?",
        "licence": "carnet de conducir", "city": "ciudad", "availability": "disponibilidad",
        "schedule": "horario", "experience": "experiencia", "start": "empiezas", "name": "nombre",
        "experience_years": "años de experiencia", "platform": "plataforma",
    },
    "en": {
        "full_time": "full-time", "part_time": "part-time", "weekends": "weekends",
        "morning": "morning", "afternoon": "afternoon", "evening": "evening", "flexible": "flexible",
        "yes": "yes", "no": "no", "none": "none", "to_review": "to be reviewed", "and": " and ",
        "year": "year", "years": "years", "in": "at",
        "approx": "{raw} (approx. {shown}; the exact day will be confirmed later)",
        "said": "{shown} (you said: {raw})",
        "intro": "Let's recap what you told me: ", "outro": "Is everything correct?",
        "licence": "driver's licence", "city": "city", "availability": "availability",
        "schedule": "schedule", "experience": "experience", "start": "start", "name": "name",
        "experience_years": "years of experience", "platform": "platform",
    },
}  # fmt: skip
_MONTHS: dict[Lang, list[str]] = {
    "es": [
        "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
        "septiembre", "octubre", "noviembre", "diciembre",
    ],
    "en": [
        "January", "February", "March", "April", "May", "June", "July", "August",
        "September", "October", "November", "December",
    ],
}  # fmt: skip


def _date(iso: str, lang: Lang) -> str:
    d = date.fromisoformat(iso)
    month = _MONTHS[lang][d.month - 1]
    return f"{d.day} de {month} de {d.year}" if lang == "es" else f"{d.day} {month} {d.year}"


def _show(field: Field, item: FieldValue, lang: Lang = "es", market: Market | None = None) -> str:
    w = {k: vocab(v, lang, market) for k, v in _WORDS[lang].items()}
    value = item.value
    if item.status is FieldStatus.NEEDS_REVIEW:
        return f"{item.raw} ({w['to_review']})"
    if field is Field.LICENCE:
        return w["yes"] if value else w["no"]
    if field is Field.AVAILABILITY and isinstance(value, list):
        return w["and"].join(w.get(str(v), str(v)) for v in value)
    if field is Field.SCHEDULE:
        return w.get(str(value), str(value))
    if field is Field.EXPERIENCE_PLATFORM and value is None:
        return w["none"]
    if field is Field.START_DATE:
        shown = _date(str(value), lang)
        # A relative phrase ("la semana que viene") is shown beside the date it became, so a
        # candidate who meant something looser can see exactly what was recorded.
        if item.note and item.note.startswith("approximate"):
            # Their words lead, so nobody is shown a precision they never claimed.
            return w["approx"].format(raw=item.raw, shown=shown)
        if item.raw and not re.search(r"\d", item.raw):
            return w["said"].format(raw=item.raw, shown=shown)
        return shown
    return str(value)


def readback(
    fields: dict[Field, FieldValue], lang: Lang = "es", market: Market | None = None
) -> str:
    """All answers in one message, for the candidate to confirm (the one long message)."""
    w = {k: vocab(v, lang, market) for k, v in _WORDS[lang].items()}

    def get(field: Field) -> str:
        return _show(field, fields[field], lang, market)

    years = fields[Field.EXPERIENCE_YEARS]
    count = get(Field.EXPERIENCE_YEARS)
    experience = f"{count} {w['year'] if years.value == 1 else w['years']}"
    if Field.EXPERIENCE_PLATFORM in fields and fields[Field.EXPERIENCE_PLATFORM].value is not None:
        experience += f" {w['in']} {get(Field.EXPERIENCE_PLATFORM)}"
    return (
        f"{w['intro']}"
        f"{w['licence']}: {get(Field.LICENCE)}; "
        f"{w['city']}: {get(Field.CITY)}; "
        f"{w['availability']}: {get(Field.AVAILABILITY)}; "
        f"{w['schedule']}: {get(Field.SCHEDULE)}; "
        f"{w['experience']}: {experience}; "
        f"{w['start']}: {get(Field.START_DATE)}; "
        f"{w['name']}: {get(Field.NAME)}. "
        f"{w['outro']}"
    )


_LABEL_KEY = {
    Field.LICENCE: "licence",
    Field.CITY: "city",
    Field.AVAILABILITY: "availability",
    Field.SCHEDULE: "schedule",
    Field.EXPERIENCE_YEARS: "experience_years",
    Field.EXPERIENCE_PLATFORM: "platform",
    Field.START_DATE: "start",
    Field.NAME: "name",
}


def confirm_summary(
    items: list[tuple[Field, FieldValue]], lang: Lang = "es", market: Market | None = None
) -> str:
    """The values we are about to save, in one phrase, for the candidate to confirm."""
    return "; ".join(
        f"{vocab(_WORDS[lang][_LABEL_KEY[f]], lang, market)}: {_show(f, v, lang, market)}"
        for f, v in items
    )
