from sazon_screening.core.areas import LOOKUP
from sazon_screening.core.loop import _MONEY, check_reply, stable_prompt  # pyright: ignore[reportPrivateUsage]
from sazon_screening.core.persona import FAQ, VOICE


def test_the_faq_names_every_service_area_so_it_cannot_disagree_with_the_rule():
    for area in {a.name for a in LOOKUP.values()}:
        assert area in FAQ, area


def test_the_faq_gives_no_figures_and_makes_no_promises():
    assert not _MONEY.search(FAQ), "an FAQ entry must never state pay"
    # Every sentence a model might copy from it would pass the same gate as its own replies.
    for entry in FAQ.splitlines()[1:]:
        answer = entry.removeprefix("- ")
        answer = answer.split("?", 1)[-1] if "?" in answer else answer
        assert check_reply(answer.strip()[:200]) in (None, "too_long"), entry


def test_anything_needing_a_client_fact_is_deferred_to_a_recruiter():
    for topic in ("Pay", "contract", "vehicle", "work permit", "date"):
        line = next(entry for entry in FAQ.splitlines() if topic.lower() in entry.lower())
        assert (
            "recruiter" in line.lower() or "no date" in line.lower() or "Do not give a date" in line
        )


def test_the_prompt_the_model_gets_includes_the_voice_and_the_faq():
    prompt = stable_prompt()
    assert VOICE in prompt and FAQ in prompt
    assert "a recruiter will confirm" in prompt.lower()
