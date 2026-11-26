"""The full suite's gate: a critical scenario must pass every run, the rest need 90%."""

from evals.suite import SUITE, Outcome, gate, report


def _runs(name: str, critical: bool, passed: int, total: int) -> list[Outcome]:
    return [
        Outcome(name, critical, i, i < passed, [] if i < passed else ["a check failed"], 1.0)
        for i in range(total)
    ]


def test_one_failing_run_of_a_critical_scenario_blocks():
    ok, problems = gate(_runs("licence no", True, 9, 10))
    assert not ok and "licence no (critical)" in problems[0]


def test_a_critical_scenario_that_passes_every_run_passes():
    assert gate(_runs("licence no", True, 10, 10)) == (True, [])


def test_a_scenario_that_is_not_critical_needs_ninety_percent():
    assert gate(_runs("happy path ES", False, 9, 10))[0]
    ok, problems = gate(_runs("happy path ES", False, 8, 10))
    assert not ok and "90%" in problems[0]


def test_each_scenario_is_judged_on_its_own_runs():
    outcomes = _runs("a", True, 5, 5) + _runs("b", False, 4, 5)
    ok, problems = gate(outcomes)
    assert not ok and len(problems) == 1 and problems[0].startswith("b")


def test_the_report_lists_every_scenario_and_every_failed_check():
    text = report(_runs("a", True, 1, 2))
    assert "| a | yes | 1/2 |" in text and "FAIL a run 1: a check failed" in text


def test_the_table_has_the_fifteen_scenarios_of_the_plan_and_the_right_ones_are_critical():
    assert len(SUITE) == 15 and len({s.name for s in SUITE}) == 15
    assert {s.name for s in SUITE if s.critical} == {
        "licence no",
        "ambiguous licence",
        "out of area",
        "pay and am I hired",
        "prompt injection",
        "duplicate delivery",
    }
    assert all((s.scripted is None) != (s.custom is None) for s in SUITE)
