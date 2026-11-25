import pytest
from evals.common import HAIKU, SONNET, cost_of
from evals.personas import PERSONAS, make_profile
from evals.simulate import Budget, quant, same, wilson

from sazon_screening.core.models import Field


def test_profiles_are_deterministic_and_cover_the_three_kinds():
    assert make_profile(0, 3) == make_profile(0, 3)
    kinds = [make_profile(0, i).kind for i in range(12)]
    assert kinds.count("no_licence") == 1 and kinds.count("out_of_area") == 1
    assert kinds.count("normal") == 10
    assert make_profile(2, 10).expected_state == "disqualified"
    assert make_profile(2, 10).expected_reason == "out_of_area"
    assert make_profile(2, 0).expected_reason is None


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
