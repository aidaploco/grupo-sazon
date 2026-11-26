import pytest

from sazon_screening.core.language import detect_language, resolve_language


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("yes", "en"),
        ("Yeah sure, go ahead", "en"),
        ("I don't have a licence", "en"),
        ("I live in Madrid and I work weekends", "en"),
        ("sí, claro", "es"),
        ("Tengo carnet y vivo en Madrid", "es"),
        ("puedo empezar el lunes", "es"),
        ("hola, buenas", "es"),
        # Neutral messages say nothing, so they never flip a conversation.
        ("ok", None),
        ("Madrid", None),
        ("2", None),
        ("Glovo", None),
        ("Ana García", None),
        ("no", None),
        ("", None),
        ("👍", None),
        # A tie says nothing either.
        ("yes sí", None),
    ],
)
def test_detector_answers_only_when_the_words_are_clear(text, expected):
    assert detect_language(text) == expected


def test_a_mixed_message_follows_the_dominant_language():
    assert detect_language("sí tengo carnet, I live in Madrid and I work weekends") == "en"
    assert detect_language("I have a licence, vivo en Madrid y puedo empezar el lunes") == "es"


def test_resolution_order_is_model_then_net_then_detector_then_stored():
    assert resolve_language("en", "es", "hola", "es") == "en"  # a real model reply wins
    assert resolve_language(None, "en", "hola", "es") == "en"  # then the safety-net read
    assert resolve_language(None, None, "yes please", "es") == "en"  # then the words
    assert resolve_language(None, None, "ok", "en") == "en"  # then what we had
    assert resolve_language(None, None, "ok", "es") == "es"
