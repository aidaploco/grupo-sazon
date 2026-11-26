"""A small code detector for the language of a short message.

The model reports the language of each reply it writes, but some turns have no model reply to
ask: the consent answer (no model reads it), a turn that hit the deadline, and every turn the
loop stops early because the message is fixed text (the read-back, the closes). On those turns
the fixed line still has to come out in the candidate's language, so code takes a first guess.

It only answers when the evidence is clear. A neutral message ("ok", "Madrid", "2", "Glovo") is
"cannot tell", and the caller keeps the conversation's current language instead of flipping it.
"""

from sazon_screening.core.models import Lang
from sazon_screening.core.validation import normalise

# Words that belong to one language only. Words both languages use (no, me, a, y, ok, taxi) are
# left out on purpose: they say nothing.
_EN = {
    "the", "i", "im", "ive", "my", "you", "your", "yes", "yeah", "yep", "sure", "hello", "hi",
    "have", "dont", "do", "am", "is", "are", "was", "work", "worked", "driver", "licence",
    "license", "live", "weekend", "weekends", "full", "part", "time", "year", "years",
    "experience", "start", "next", "monday", "tuesday", "wednesday", "thursday", "friday",
    "saturday", "sunday", "thanks", "thank", "please", "can", "would", "name", "car", "bike",
    "motorbike", "morning", "afternoon", "evening", "night", "delivery", "deliver", "not",
    "also", "and", "of", "in", "from", "with", "but", "what", "when", "how", "about", "pay",
    "job", "tomorrow", "today", "week", "month", "january", "february", "march", "april",
    "may", "june", "july", "august", "september", "october", "november", "december",
}  # fmt: skip
_ES = {
    "el", "la", "los", "las", "de", "del", "que", "soy", "tengo", "tienes", "vivo", "mi", "mis",
    "llamo", "si", "claro", "vale", "gracias", "hola", "por", "para", "con", "sin", "anos",
    "ano", "puedo", "empezar", "carnet", "licencia", "tiempo", "completo", "medio", "fines",
    "semana", "trabajo", "quiero", "buenas", "dale", "adelante", "manana", "tarde", "noche",
    "coche", "moto", "repartidor", "reparto", "experiencia", "ninguna", "ninguno", "cuando",
    "como", "cuanto", "pago", "sueldo", "lunes", "martes", "miercoles", "jueves", "viernes",
    "sabado", "domingo", "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
    "agosto", "septiembre", "octubre", "noviembre", "diciembre", "pero", "tambien", "estoy",
    "es", "un", "una", "en", "muy", "aqui", "ahora", "desde", "hace", "dias", "mes",
}  # fmt: skip
# "en", "es", "in", "may", "march", "pay" exist in both languages; the words below are removed
# from whichever set would give a wrong signal.
_SHARED = {"en", "es", "may", "march", "me", "a"}
_EN -= _SHARED
_ES -= _SHARED


def detect_language(text: str) -> Lang | None:
    """ "es" or "en" when the message clearly is one, otherwise None (cannot tell)."""
    tokens = normalise(text).replace("'", "").split()
    english = sum(1 for t in tokens if t in _EN)
    spanish = sum(1 for t in tokens if t in _ES)
    if english == spanish:
        return None
    return "en" if english > spanish else "es"


def resolve_language(model: Lang | None, net: Lang | None, text: str, stored: Lang) -> Lang:
    """The language for this turn's fixed lines: a real model reply first (it wrote in the
    candidate's language), then the safety-net read, then the detector, then what we had."""
    return model or net or detect_language(text) or stored
