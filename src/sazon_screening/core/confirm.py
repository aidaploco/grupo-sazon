"""The yes/no judge. Consent and the read-back both route through it.

Obvious answers are decided in code, with no model call: cheaper, instant, and the
same every time. Only a reply code cannot classify goes to the model. Any failure
(an exception, a malformed verdict) is "unclear", never "yes": a confirmation we
cannot read is not a confirmation.
"""

from sazon_screening.core.ports import LLM, YesNo
from sazon_screening.core.validation import normalise

_YES = {
    "si", "yes", "y", "s", "claro", "vale", "ok", "okay", "dale", "correcto", "perfecto",
    "adelante", "sip", "yep", "yeah", "seguimos", "continuar", "continua", "de acuerdo",
    "por supuesto", "si claro", "si por favor", "todo correcto", "esta bien", "all good",
    "sounds good", "that is right", "thats right", "si todo bien", "si todo correcto",
    "yes please", "yes sure", "yeah sure", "sure", "of course", "yes of course", "sure thing",
    "go ahead", "yes go ahead", "yes that is right", "yes thats right", "yes correct",
    "yes all good", "yes everything is correct", "correct", "right", "thats correct",
}  # fmt: skip
_NO = {
    "no", "n", "nope", "nop", "negativo", "no gracias", "no quiero", "no thanks", "no thank you",
    "no i do not", "i do not agree", "i dont agree", "not now", "no no", "no way",
}  # fmt: skip


def quick(text: str) -> YesNo | None:
    """A yes or no we can read without a model. None means we cannot tell."""
    n = normalise(text)
    if n in _YES:
        return "yes"
    if n in _NO:
        return "no"
    return None


# A yes that can just as well mean "I'm here, go on" as "that is correct".
_BARE_YES = {
    "si", "yes", "y", "s", "claro", "vale", "ok", "okay", "dale", "adelante", "seguimos", "sip",
    "yep", "yeah", "sure", "continuar", "continua", "continue", "de acuerdo", "por supuesto",
    "of course", "go ahead",
}  # fmt: skip


def is_bare_yes(text: str) -> bool:
    """A yes with nothing in it that says what is being agreed to ("sí", "vale", "ok")."""
    return normalise(text) in _BARE_YES


def judge(llm: LLM, text: str) -> YesNo:
    answer = quick(text)
    if answer is not None:
        return answer
    try:
        verdict = llm.judge_yes_no(text)
    except Exception:  # noqa: BLE001 - any failure of the judge means "we cannot tell"
        return "unclear"
    return verdict if verdict in ("yes", "no", "unclear") else "unclear"
