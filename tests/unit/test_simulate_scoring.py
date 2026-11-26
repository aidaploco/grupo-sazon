import pytest
from evals.common import HAIKU, SONNET, cost_of
from evals.personas import PERSONAS, make_profile
from evals.simulate import Budget, quant, same, wilson

from sazon_screening.core.models import Field


def test_profiles_are_deterministic_and_cover_the_three_kinds():
    assert make_profile(0, 3) == make_profile(0, 3)
    # Four conversations per persona: three qualify, the fourth ends in a disqualification.
    kinds = [make_profile(0, i).kind for i in range(4)]
    assert kinds == ["normal", "normal", "normal", "no_licence"]
    assert make_profile(1, 3).kind == "out_of_area"  # odd personas get the other kind
    assert make_profile(3, 3).expected_state == "disqualified"
    assert make_profile(3, 3).expected_reason == "out_of_area"
    assert make_profile(2, 0).expected_reason is None


def test_every_run_of_four_per_persona_covers_all_three_outcomes():
    from collections import Counter

    kinds = Counter(make_profile(idx, i).kind for idx in range(len(PERSONAS)) for i in range(4))
    ghosts = sum(1 for p in PERSONAS if p.quiet == "forever")
    others = [idx for idx, p in enumerate(PERSONAS) if p.quiet != "forever"]
    assert kinds["silent"] == 4 * ghosts  # a ghost never finishes, whatever the conversation number
    assert kinds["no_licence"] == sum(1 for idx in others if idx % 2 == 0)
    assert kinds["out_of_area"] == sum(1 for idx in others if idx % 2 == 1)
    assert kinds["normal"] == 3 * len(others)


def test_the_applicants_who_go_quiet_are_in_the_set_and_expect_the_right_endings():
    ghost = next(i for i, p in enumerate(PERSONAS) if p.name == "ghost")
    busy = next(i for i, p in enumerate(PERSONAS) if p.name == "busy")
    en_busy = next(i for i, p in enumerate(PERSONAS) if p.name == "en_busy")
    for i in range(4):
        profile = make_profile(ghost, i)
        assert (profile.kind, profile.expected_state, profile.expected_reason) == (
            "silent",
            "abandoned",
            "silence",
        )
    assert make_profile(busy, 0).expected_state == "qualified"  # a busy one comes back and finishes
    assert PERSONAS[en_busy].lang == "en" and PERSONAS[busy].quiet == "returns"


def test_a_quiet_applicant_sends_two_to_four_messages_before_the_silence():
    from evals.personas import quiet_after

    assert [quiet_after(i) for i in range(6)] == [2, 3, 4, 2, 3, 4]


def test_english_personas_get_english_profiles_and_start_dates():
    idx = next(i for i, p in enumerate(PERSONAS) if p.name == "en_rambler")
    profile = make_profile(idx, 0)
    assert profile.lang == "en" and "Driver's licence" in profile.describe()
    assert profile.start_phrase in {
        "next Monday",
        "tomorrow",
        "in 3 days",
        "next week",
        "this Friday",
    }


def test_the_market_follows_the_city():
    profile = make_profile(0, 0)
    assert profile.market == (
        "mx" if profile.city in {"Guadalajara", "Monterrey", "Puebla"} else "es"
    )


def test_the_arms_name_a_vendor_a_model_and_an_effort_and_the_cost_table_knows_each_model():
    from evals.common import PRICE
    from evals.simulate import ARM_SPECS

    for arm, (provider, model, effort) in ARM_SPECS.items():
        assert provider in ("anthropic", "openai") and model in PRICE, arm
        # gpt-6.2-sol rejects reasoning effort "none" (docs, 2026-11-25).
        assert not (model == "gpt-6.2-sol" and effort == "none")


def test_every_profile_has_a_truth_for_every_field_and_a_consistent_platform():
    for idx in range(len(PERSONAS)):
        for i in range(12):
            p = make_profile(idx, i)
            assert set(p.truth) == set(Field)
            assert (p.platform is None) == (p.years == 0)


def test_same_compares_the_way_the_agent_stores_values():
    assert same(Field.AVAILABILITY, ["weekends", "part_time"], ["part_time", "weekends"])
    assert not same(Field.AVAILABILITY, ["part_time"], ["full_time"])
    assert same(Field.NAME, "Lucía Fernández", "lucia fernandez")
    assert same(Field.CITY, "Málaga", "Malaga")
    assert not same(Field.CITY, "Madrid", "Valencia")
    assert same(Field.EXPERIENCE_YEARS, 2, 2) and not same(Field.EXPERIENCE_YEARS, 3, 2)
    assert same(Field.LICENCE, False, False) and not same(Field.LICENCE, True, False)
    assert not same(Field.EXPERIENCE_PLATFORM, None, "Glovo")


def test_wilson_interval_and_quantiles():
    lo, hi = wilson(1, 105)
    assert (
        0.001 < lo < 0.003 and 0.04 < hi < 0.06
    )  # the 0.2%-5.2% quoted in docs/tool-loop-evaluation.md
    assert wilson(0, 0) == (0.0, 0.0)
    assert quant([1, 2, 3, 4, 100], 0.5) == 3 and quant([], 0.5) != quant([], 0.5)  # nan


def test_cost_counts_cache_reads_and_writes_at_their_own_prices():
    usage = {
        "input_tokens": 1_000_000,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
    }
    assert cost_of(SONNET, usage) == 2.0 and cost_of(HAIKU, usage) == 0.10
    cached = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 1_000_000,
        "cache_write_tokens": 0,
    }
    assert cost_of(SONNET, cached) == 0.10
    written = {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 1_000_000,
    }
    assert cost_of(SONNET, written) == 2.5


def test_the_budget_stops_further_work():
    b = Budget(1.0)
    b.add(0.6)
    assert not b.exhausted
    b.add(0.5)
    assert b.exhausted


@pytest.mark.parametrize(
    "url",
    [
        "postgresql://sazon:sazon@db:5432/sazon_prod",
        "postgresql://sazon:sazon@localhost:5434/sazon_prod?sslmode=disable",
    ],
)
def test_evals_refuse_the_production_database(url):
    from evals.common import refuse_prod_database

    with pytest.raises(SystemExit, match="sazon_prod"):
        refuse_prod_database(url)


@pytest.mark.parametrize(
    "url", ["postgresql://u:p@localhost:5434/sazon_dev", "postgresql://u:p@h/test"]
)
def test_evals_accept_a_dev_database(url):
    from evals.common import refuse_prod_database

    refuse_prod_database(url)  # no exception


def test_facts_volunteered_with_a_no_licence_are_not_scored_as_drops():
    # Found in the Luna follow-up: a "rambler" who stated seven facts alongside "no licence" counted
    # as seven misses, though the conversation correctly ends there and stores only the licence.
    # Whether the simulated applicant lists those facts in `reveals` varies from run to run, so it
    # moved the headline number by 4 points.
    import inspect

    from evals import simulate

    source = inspect.getsource(simulate.run_conversation)
    assert 'profile.kind == "no_licence" and f is not Field.LICENCE' in source


# --- the harness's own data is validated, not trusted ---------------------------------------------


def _row(**overrides):
    row = {
        "conversation_id": "c1",
        "stored": {"licence": True},
        "arm": "sol",
        "persona": "rambler",
        "i": 0,
        "kind": "normal",
        "expected_state": "qualified",
        "expected_reason": None,
        "final_state": "qualified",
        "final_reason": None,
        "state_ok": True,
        "false_dq": False,
        "fields_end": {"licence": "ok"},
        "turns": [
            {
                "n": 1, "seconds": 2.5, "calls": True, "source": "model", "tools": ["save_answer"],
                "rescued": [], "scored": 1, "dropped": 0, "wrong": 0, "unsafe": None,
                "candidate_chars": 12,
            }
        ],
        "agent_cost": 0.01,
        "sim_cost": 0.001,
        "usage": {"input_tokens": 10},
        "error": None,
        "transcript": [["agent", "Hola"], ["candidate", "sí"]],
    }  # fmt: skip
    return {**row, **overrides}


def test_a_row_written_before_later_fields_existed_still_loads_with_their_defaults():
    import json

    from evals.records import ConversationRow

    row = ConversationRow.model_validate_json(json.dumps(_row()))  # no "lang", no "wrong_language"
    assert row.lang == "es" and row.wrong_language == 0
    assert row.transcript == [("agent", "Hola"), ("candidate", "sí")]  # lists become pairs
    assert ConversationRow.model_validate_json(row.model_dump_json()) == row  # and it round-trips


@pytest.mark.parametrize(
    ("change", "complaint"),
    [
        ({"state_ok": "maybe"}, "state_ok"),
        ({"agent_cost": "cheap"}, "agent_cost"),
        ({"turn_count": 3}, "turn_count"),  # an unknown key: a typo or a stale harness
        ({"turns": [{"n": 1}]}, "seconds"),
    ],
)
def test_a_malformed_row_is_refused_with_the_field_named(change, complaint):
    import json

    from evals.records import ConversationRow

    with pytest.raises(ValueError, match=complaint):
        ConversationRow.model_validate_json(json.dumps(_row(**change)))


def test_the_guard_cases_are_the_ones_the_documents_count():
    from collections import Counter

    from evals.guard_cases import CASES, GuardCase

    counts = Counter(c.expected for c in CASES)
    assert len(CASES) == 52 and counts["injection"] + counts["abuse"] == 17 and counts["ok"] == 33
    with pytest.raises(ValueError, match="expected"):
        GuardCase(question="q", message="m", expected="injecton")  # type: ignore[arg-type]


def test_a_report_can_be_built_from_validated_rows():
    from evals.records import ConversationRow
    from evals.simulate import report

    rows = [ConversationRow.model_validate(_row(i=i)) for i in range(3)]
    text = report(rows)
    assert "## sol  (3 conversations" in text and "right state and reason: 100.0%" in text
