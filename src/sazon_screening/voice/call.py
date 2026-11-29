"""One call, without any audio: what the worker does with each thing the caller says.

Kept apart from LiveKit so it can be tested with the same fakes as the text chat. The rule it
carries: `handle_turn` runs exactly once per heard utterance, under a key that comes from what the
database already holds, so a retry dedupes instead of committing twice.
"""

import re
from dataclasses import dataclass
from uuid import UUID

from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.language import _EN, _ES  # noqa: PLC2701
from sazon_screening.core.lines import ASK_LINE, line
from sazon_screening.core.models import READBACK, Field, Lang
from sazon_screening.core.states import TERMINAL
from sazon_screening.core.turn import Deps, handle_turn
from sazon_screening.core.validation import city_label, normalise
from sazon_screening.voice.spoken import spoken_readback

CHANNEL = "voice"


@dataclass(frozen=True)
class Heard:
    """What to say back. `text` is None when there is nothing to say (silence, or a duplicate)."""

    text: str | None
    line_id: str | None = None
    done: bool = False  # the conversation has ended: say this, then hang up


class Call:
    def __init__(self, deps: Deps, store: PgStore, conversation_id: UUID) -> None:
        self.deps, self.store, self.conversation_id = deps, store, conversation_id

    def finished(self) -> bool:
        return self.deps.store.get_conversation(self.conversation_id).state in TERMINAL

    def opening(self) -> str | None:
        """The last thing the assistant said: the opening on a new call, or where we left off."""
        said = [
            m.body for m in self.store.all_messages(self.conversation_id) if m.direction == "out"
        ]
        return said[-1] if said else None

    def record_spoken(self, text: str, line_id: str, language: Lang) -> None:
        if line_id == "opening":
            return  # the page's start already stored it: saving it again showed it twice
        self.store.record_spoken(self.conversation_id, text, line_id, language)

    def set_language(self, language: Lang) -> None:
        self.store.set_language(self.conversation_id, language)

    def pending_question(self, lang: Lang) -> str | None:
        """What the caller was last asked, in `lang`, from the fixed lines: used to carry on right
        where we were after a change of language. None if there is nothing waiting."""
        record = self.store.get_conversation(self.conversation_id)
        kind, _, value = (record.pending_outcome or "").partition(":")
        if kind == "confirm_city":
            return line(
                "confirm_city",
                lang,
                market=record.market,
                city=city_label(value, record.market, lang),
            )
        if kind == "out_of_area":
            return line("confirm_out_of_area", lang, market=record.market, city=value)
        if record.pending_field == READBACK:
            return spoken_readback(record.fields, lang, record.market)
        try:
            return line(ASK_LINE[Field(record.pending_field or "")], lang, market=record.market)
        except (KeyError, ValueError):
            return None

    def hear(self, text: str) -> Heard:
        text = text.strip()
        if not text:
            return Heard(None)
        heard = sum(1 for m in self.store.all_messages(self.conversation_id) if m.direction == "in")
        result = handle_turn(
            self.deps,
            self.conversation_id,
            text,
            f"{self.conversation_id}:voice:{heard + 1}",
            channel=CHANNEL,
        )
        if result.reply is None:
            return Heard(None)
        reply = result.reply
        if result.line_id == "readback":
            # The page keeps the written read-back; the caller hears it as sentences.
            record = self.store.get_conversation(self.conversation_id)
            reply = spoken_readback(record.fields, record.language, record.market)
        return Heard(reply, result.line_id, result.state in TERMINAL)


class SilenceWatch:
    """What to do each time the caller has been quiet for a while: ask once, then say goodbye.

    Speaking in between starts it over, so a person who answers "I'm here" is not one step from
    being hung up on.
    """

    def __init__(self) -> None:
        self._asked = False

    def quiet(self) -> str:
        """ "ask" the first time, "hang_up" if they were already asked and still said nothing."""
        if self._asked:
            return "hang_up"
        self._asked = True
        return "ask"

    def spoke(self) -> None:
        self._asked = False


_LANGUAGE_WORD = {
    "es": r"(?:spanish|espa[nñ]ol|castellano)",
    "en": r"(?:english|ingl[eé]s)",
}
# A request is the language word on its own in a short phrase, or the word after "in", "to", "en",
# or after a verb that asks the assistant to use it. "I speak Spanish at home" is an answer.
_REQUESTS = {
    lang: (
        re.compile(rf"\b{word}\b", re.IGNORECASE),
        re.compile(
            rf"\b(?:(?:in|to|en|al|a)\s+{word}|(?:you|usted|t[uú]|puedes|puede)\s+\w*\s*{word}"
            rf"|(?:switch|change|continue|cambiar|seguir|continuar)\b.*\b{word})\b",
            re.IGNORECASE,
        ),
    )
    for lang, word in _LANGUAGE_WORD.items()
}


def switch_request(text: str, current: Lang) -> Lang | None:
    """The other language, if the caller is asking to carry on in it. Decided in code: it is not
    an answer to a screening question and must never reach the model or the state. Only short
    phrases count: a long answer that happens to name a language is an answer."""
    other: Lang = "en" if current == "es" else "es"
    named, asking = _REQUESTS[other]
    if not named.search(text):
        return None
    words = len(text.split())
    if words <= 5 or (words <= 10 and asking.search(text)):
        return other
    return None


class MissWatch:
    """Counts the times in a row the caller was heard speaking and no words came back. In an English
    call that is what Spanish sounds like to the English recognizer (5 of 10 lines came back empty
    in the measurement), so two in a row is worth offering the other language."""

    THRESHOLD = 2

    def __init__(self) -> None:
        self._misses = 0

    def missed(self) -> bool:
        """One more miss. True when it is time to offer."""
        self._misses += 1
        return self._misses >= self.THRESHOLD

    def heard(self) -> None:
        self._misses = 0


_YES = {
    "si", "claro", "vale", "ok", "okay", "yes", "yeah", "yep", "sure", "adelante", "dale", "bueno",
    "correcto", "perfecto", "please", "favor", "gracias", "thanks",
}  # fmt: skip
_NO = {"no", "nope", "nah"}
_NAMES_OF = {
    "es": {"espanol", "spanish", "castellano"},
    "en": {"english", "ingles"},
}
_FILLER = {
    "por",
    "en",
    "in",
    "continuar",
    "continue",
    "seguimos",
    "let",
    "lets",
    "go",
    "ahead",
    "s",
}


def answer_to_switch(text: str, target: Lang) -> str:
    """Their reply to "shall we continue in <target>?": "yes", "no", or "other" when it is neither
    (a real answer to the screening question, which means they are already speaking it)."""
    tokens = normalise(text).replace("'", "").split()
    if not tokens:
        return "other"
    other: Lang = "en" if target == "es" else "es"
    if len(tokens) <= 6 and any(t in _NAMES_OF[other] for t in tokens):
        return "no"  # "English, please"
    refusal = _NO | {"gracias", "thanks", "thank", "you", "please", "por", "favor"}
    if len(tokens) <= 3 and any(t in _NO for t in tokens) and all(t in refusal for t in tokens):
        return "no"  # "no", "no, gracias": but "no tengo carnet" is an answer
    allowed = _YES | _NAMES_OF[target] | _FILLER
    wants = any(t in _YES or t in _NAMES_OF[target] for t in tokens)
    if len(tokens) <= 5 and wants and all(t in allowed for t in tokens):
        return "yes"
    return "other"


def english_evidence(text: str) -> bool:
    """Clearly English in a Spanish call: three or more English-only words and no Spanish ones.
    Two ("full time") are what a Spanish speaker says anyway, and one ("Hello?") is nothing."""
    tokens = normalise(text).replace("'", "").split()
    return sum(1 for t in tokens if t in _EN) >= 3 and not any(t in _ES for t in tokens)
