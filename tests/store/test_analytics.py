"""The analytics strip: SQL over seeded conversations, checked against numbers counted by hand."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg
import pytest


def _at(day: int, hour: int = 10) -> datetime:
    return datetime(2026, 11, day, hour, tzinfo=UTC)


def seed(
    url: str,
    state: str,
    started: datetime,
    *,
    seconds: float | None = None,
    reason: str | None = None,
    pending: str | None = None,
    consented: bool = True,
    disposition: str | None = None,
) -> UUID:
    """One conversation exactly as described. Returns its candidate id."""
    ended = started + timedelta(seconds=seconds) if seconds is not None else None
    with psycopg.connect(url, autocommit=True) as conn:
        cand = conn.execute("INSERT INTO candidates DEFAULT VALUES RETURNING id").fetchone()
        assert cand is not None
        conn.execute(
            "INSERT INTO conversations (candidate_id, channel, market, state, outcome_reason, "
            "pending_field, consented_at, started_at, ended_at, disposition) "
            "VALUES (%s, 'web', 'es', %s, %s, %s, %s, %s, %s, %s)",
            (
                cand[0],
                state,
                reason,
                pending,
                started if consented else None,
                started,
                ended,
                disposition,
            ),
        )
    return cand[0]


@pytest.fixture
def week(postgres_url, store):
    """Thirteen conversations. Counted by hand:

    finished (5): qualified 60 s, qualified 120 s, out_of_area 180 s, no_licence 30 s,
                  needs_review 90 s            -> average 96 s, median 90 s
    gone quiet for good (6): consent declined, never answered the consent question,
                  licence x2, city, readback
    quiet right now (1): stalled at experience_years;  still talking (1)
    """
    u = postgres_url
    seed(u, "qualified", _at(1), seconds=60)
    seed(u, "qualified", _at(2), seconds=120)
    seed(u, "disqualified", _at(3, 0), seconds=180, reason="out_of_area")  # exactly 3 Nov 00:00
    seed(u, "disqualified", _at(3, 0), seconds=30, reason="no_licence")
    seed(u, "needs_review", _at(4), seconds=90, reason="unvalidated_field")
    seed(u, "abandoned", _at(5), seconds=999, reason="silence", pending="licence")
    seed(u, "abandoned", _at(5), seconds=999, reason="silence", pending="licence")
    seed(u, "abandoned", _at(6, 0), seconds=5, reason="consent_declined", consented=False)
    seed(u, "abandoned", _at(6), seconds=999, reason="silence", consented=False)
    seed(u, "abandoned", _at(7), seconds=999, reason="silence", pending="city")
    seed(u, "stalled", _at(8), pending="experience_years")
    seed(u, "in_progress", _at(9), pending="start_date")
    seed(u, "abandoned", _at(10), seconds=999, reason="silence", pending="readback")
    return store


def test_the_whole_period_matches_the_hand_count(week):
    a = week.analytics()
    assert (a["started"], a["completed"]) == (13, 5)
    assert a["completion_rate"] == pytest.approx(5 / 13)
    assert a["by_state"] == {
        "qualified": 2,
        "disqualified": 2,
        "needs_review": 1,
        "abandoned": 6,
        "stalled": 1,
        "in_progress": 1,
    }
    assert a["duration"] == {"count": 5, "average_s": 96.0, "median_s": 90.0}
    assert a["drop_off"] == [
        {"stage": "consent", "abandoned": 2, "quiet": 0},
        {"stage": "licence", "abandoned": 2, "quiet": 0},
        {"stage": "city", "abandoned": 1, "quiet": 0},
        {"stage": "experience_years", "abandoned": 0, "quiet": 1},
        {"stage": "readback", "abandoned": 1, "quiet": 0},
    ]
    assert a["disqualified"] == [
        {"reason": "no_licence", "count": 1},
        {"reason": "out_of_area", "count": 1},
    ]


def test_a_range_includes_its_start_and_excludes_its_end(week):
    a = week.analytics(_at(3, 0), _at(6, 0))  # 3 Nov 00:00 in, 6 Nov 00:00 out
    assert (a["started"], a["completed"]) == (5, 3)
    assert a["duration"] == {"count": 3, "average_s": 100.0, "median_s": 90.0}
    assert a["by_state"]["abandoned"] == 2
    assert [d["stage"] for d in a["drop_off"]] == ["licence"]  # the 6 Nov rows are outside
    assert {d["reason"] for d in a["disqualified"]} == {"out_of_area", "no_licence"}


def test_open_ended_ranges(week):
    assert week.analytics(start=_at(9))["started"] == 2
    assert week.analytics(end=_at(2))["started"] == 1


def test_an_empty_period_has_counts_of_zero_and_no_rate(store):
    a = store.analytics()
    assert (a["started"], a["completed"], a["completion_rate"]) == (0, 0, None)
    assert a["duration"] == {"count": 0, "average_s": None, "median_s": None}
    assert a["drop_off"] == [] and a["disqualified"] == [] and a["by_state"] == {}


def test_a_period_with_no_finished_conversation_has_no_duration(postgres_url, store):
    seed(postgres_url, "in_progress", _at(1), pending="city")
    a = store.analytics()
    assert (a["started"], a["completed"], a["completion_rate"]) == (1, 0, 0.0)
    assert a["duration"]["average_s"] is None


def test_the_median_ignores_one_applicant_who_came_back_a_day_later(postgres_url, store):
    for seconds in (60, 70, 80, 24 * 3600):
        seed(postgres_url, "qualified", _at(1), seconds=seconds)
    d = store.analytics()["duration"]
    assert d["median_s"] == 75.0 and d["average_s"] > 20000


def test_only_disqualified_conversations_count_towards_disqualification_reasons(
    postgres_url, store
):
    seed(postgres_url, "disqualified", _at(1), seconds=10, reason="no_licence")
    seed(postgres_url, "needs_review", _at(1), seconds=10, reason="ambiguous_licence")
    seed(postgres_url, "abandoned", _at(1), seconds=10, reason="silence", pending="city")
    assert store.analytics()["disqualified"] == [{"reason": "no_licence", "count": 1}]


def test_a_recruiters_decision_changes_no_number(postgres_url, store):
    seed(
        postgres_url,
        "disqualified",
        _at(1),
        seconds=10,
        reason="no_licence",
        disposition="advanced",
    )
    seed(postgres_url, "qualified", _at(1), seconds=10, disposition="rejected")
    a = store.analytics()
    assert a["by_state"] == {"disqualified": 1, "qualified": 1} and a["completed"] == 2


def test_an_erased_candidate_is_gone_from_the_numbers(postgres_url, store):
    gone = seed(postgres_url, "qualified", _at(1), seconds=10)
    seed(postgres_url, "qualified", _at(1), seconds=30)
    assert store.analytics()["completed"] == 2
    store.erase_candidate(gone, actor="recruiter", reason="request")
    a = store.analytics()
    assert (a["started"], a["completed"]) == (1, 1) and a["duration"]["average_s"] == 30.0
