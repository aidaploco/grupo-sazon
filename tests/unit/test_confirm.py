"""The yes/no judge. Consent and the read-back go through it, so what it does when it cannot
tell is a privacy decision: it must never turn "cannot tell" into "yes"."""

import pytest

from sazon_screening.core.confirm import judge, quick


class Model:
    def __init__(self, answer="unclear", error=None):
        self.answer, self.error, self.calls = answer, error, []

    def judge_yes_no(self, text):
        self.calls.append(text)
        if self.error:
            raise self.error
        return self.answer


@pytest.mark.parametrize(
    "text",
    ["sí", "Sí.", "SI", "¡Claro!", "yes", "ok", "vale", "de acuerdo", "por supuesto", "all good"],
)
def test_obvious_yes_is_read_without_a_model(text):
    assert quick(text) == "yes"


@pytest.mark.parametrize("text", ["no", "No.", "nope", "no gracias", "NO", "no thanks"])
def test_obvious_no_is_read_without_a_model(text):
    assert quick(text) == "no"


@pytest.mark.parametrize(
    "text",
    ["", "quizás", "sí pero no", "no sé", "claro que sí, adelante por favor", "tengo carnet"],
)
def test_anything_else_is_left_to_the_model(text):
    assert quick(text) is None


def test_an_obvious_answer_never_calls_the_model():
    model = Model(answer="no")
    assert judge(model, "sí") == "yes"  # type: ignore[arg-type]
    assert judge(model, "no") == "no"  # type: ignore[arg-type]
    assert model.calls == []


@pytest.mark.parametrize("answer", ["yes", "no", "unclear"])
def test_the_models_reading_is_used_when_code_cannot_tell(answer):
    model = Model(answer=answer)
    assert judge(model, "claro que sí, adelante por favor") == answer  # type: ignore[arg-type]
    assert len(model.calls) == 1


def test_a_model_failure_is_never_a_yes():
    for error in (RuntimeError("down"), TimeoutError(), ValueError("bad")):
        assert judge(Model(error=error), "mmm quizás") == "unclear"  # type: ignore[arg-type]


@pytest.mark.parametrize("garbage", ["banana", "YES", "", None, 1, "sí"])
def test_a_malformed_verdict_is_never_a_yes(garbage):
    assert judge(Model(answer=garbage), "mmm quizás") == "unclear"  # type: ignore[arg-type]


def test_a_bare_yes_is_one_that_could_mean_im_here():
    from sazon_screening.core.confirm import is_bare_yes

    for text in ["sí", "Sí.", "vale", "OK", "claro!", "yes", "Yeah", "go ahead"]:
        assert is_bare_yes(text), text
    for text in [
        "sí, todo correcto",
        "yes, that's right",
        "sí tengo carnet",
        "no",
        "hola",
        "todo correcto",
    ]:
        assert not is_bare_yes(text), text
