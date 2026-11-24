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
}  # fmt: skip
_NO = {"no", "n", "nope", "nop", "negativo", "no gracias", "no quiero", "no thanks", "no thank you"}


def quick(text: str) -> YesNo | None:
    """A yes or no we can read without a model. None means we cannot tell."""
    n = normalise(text)
    if n in _YES:
        return "yes"
    if n in _NO:
        return "no"
    return None


def judge(llm: LLM, text: str) -> YesNo:
    answer = quick(text)
    if answer is not None:
        return answer
    try:
        verdict = llm.judge_yes_no(text)
    except Exception:  # noqa: BLE001 - any failure of the judge means "we cannot tell"
        return "unclear"
    return verdict if verdict in ("yes", "no", "unclear") else "unclear"
