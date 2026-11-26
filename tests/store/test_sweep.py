"""The sweeper's claim on a conversation, against a real Postgres."""

import threading
import time
from datetime import UTC, datetime, timedelta
from uuid import UUID

import psycopg

from sazon_screening.core.silence import Nudge, SilencePolicy, Stall, decide
from sazon_screening.core.states import State
from tests.store.test_store import _commit, _out

POLICY = SilencePolicy()
NOW = datetime(2026, 11, 24, 11, 0, tzinfo=UTC)


def _silent_conversations(store, url: str, how_many: int, silent: timedelta) -> list[UUID]:
    ids = []
    for _ in range(how_many):
        record = store.create_conversation(channel="console", market="es")
        store.commit_turn(_commit(record, new_state=State.IN_PROGRESS, outbound=_out(record, "o")))
        ids.append(record.id)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(
            "UPDATE conversations SET pending_since = %s, consented_at = %s WHERE id = ANY(%s)",
            (NOW - silent, NOW - silent - timedelta(hours=1), ids),
        )
    return ids


def _sweep(store, **kwargs):
    return store.sweep(
        lambda record: decide(record, NOW, POLICY),
        due_before=NOW - POLICY.stall_after,
        in_flight_after=NOW - timedelta(seconds=60),
        **kwargs,
    )


def test_two_workers_never_act_on_the_same_conversation(store, postgres_url):
    ids = _silent_conversations(store, postgres_url, 8, timedelta(minutes=20))
    started = threading.Barrier(2)
    results: list[list] = []

    def worker():
        started.wait()

        def slow_decide(record):
            time.sleep(0.05)  # hold the row lock long enough for the other worker to collide
            return decide(record, NOW, POLICY)

        results.append(
            store.sweep(
                slow_decide,
                due_before=NOW - POLICY.stall_after,
                in_flight_after=NOW - timedelta(seconds=60),
            )
        )

    threads = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    acted = [conversation_id for batch in results for conversation_id, _ in batch]
    assert sorted(acted) == sorted(ids)  # every conversation exactly once, by someone
    with psycopg.connect(postgres_url) as conn:
        stalled = conn.execute(
            "SELECT count(*) FROM conversations WHERE id = ANY(%s) AND state = 'stalled'", (ids,)
        ).fetchone()
        rows = conn.execute(
            "SELECT count(*) FROM transitions WHERE conversation_id = ANY(%s) AND to_state = 'stalled'",
            (ids,),
        ).fetchone()
    assert stalled == (8,) and rows == (8,)  # and one transition row each, not two


def test_a_second_sweep_has_nothing_left_to_do(store, postgres_url):
    _silent_conversations(store, postgres_url, 3, timedelta(minutes=20))
    assert len(_sweep(store)) == 3
    assert _sweep(store) == []  # stalled and not yet due for a nudge


def test_a_row_that_fails_does_not_stop_the_sweep(store, postgres_url):
    ids = _silent_conversations(store, postgres_url, 3, timedelta(minutes=20))

    def decide_but_fail_on_the_second(record):
        if record.id == ids[1]:
            raise RuntimeError("a bad row")
        return Stall()

    done = store.sweep(
        decide_but_fail_on_the_second,
        due_before=NOW - POLICY.stall_after,
        in_flight_after=NOW - timedelta(seconds=60),
    )
    assert sorted(c for c, _ in done) == sorted([ids[0], ids[2]])
    assert (
        store.get_conversation(ids[1]).state is State.IN_PROGRESS
    )  # untouched, tried again next tick
    assert store.get_conversation(ids[0]).state is State.STALLED


def test_the_sweep_respects_its_limit_and_takes_the_longest_waiting_first(store, postgres_url):
    ids = _silent_conversations(store, postgres_url, 4, timedelta(minutes=20))
    with psycopg.connect(postgres_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE conversations SET pending_since = %s WHERE id = %s",
            (NOW - timedelta(hours=1), ids[3]),
        )
    done = _sweep(store, limit=1)
    assert [c for c, _ in done] == [ids[3]]


def test_a_conversation_waiting_on_no_one_is_not_a_candidate(store, postgres_url):
    record = store.create_conversation(channel="console", market="es")  # new: nothing sent yet
    with psycopg.connect(postgres_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE conversations SET pending_since = %s WHERE id = %s",
            (NOW - timedelta(days=9), record.id),
        )
    assert _sweep(store) == []  # a conversation still in `new` is not swept


# --- the worker's one pass, and its settings --------------------------------------------------------


def test_run_once_applies_the_rules_with_the_given_clock(store, postgres_url):
    from sazon_screening.worker import run_once
    from tests.fakes import FakeClock

    ids = _silent_conversations(store, postgres_url, 2, timedelta(minutes=20))
    done = run_once(store, FakeClock(NOW), POLICY)
    assert sorted(c for c, _ in done) == sorted(ids)
    assert all(store.get_conversation(i).state is State.STALLED for i in ids)
    assert run_once(store, FakeClock(NOW), POLICY) == []


def test_the_policy_comes_from_settings_and_a_demo_can_use_seconds():
    from sazon_screening.settings import Settings
    from sazon_screening.worker import silence_policy

    default = silence_policy(Settings(_env_file=None, database_url="postgresql://u:p@h/d"))  # type: ignore[call-arg]
    assert default == SilencePolicy()  # 10 min, 4 h and 24 h, 72 h, quiet from 21 to 08
    demo_settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql://u:p@h/d",
        stall_after_minutes=0.1,
        nudge_after_hours=(0.001, 0.002),
        abandon_after_hours=0.01,
    )
    demo = silence_policy(demo_settings)
    assert demo.stall_after == timedelta(seconds=6) and demo.nudge_after[0] == timedelta(
        seconds=3.6
    )


def test_a_nudge_that_skipped_an_earlier_one_counts_both_as_sent(store, postgres_url):
    (conversation_id,) = _silent_conversations(store, postgres_url, 1, timedelta(hours=30))
    nudge = Nudge(index=2, skipped=1, line_id="nudge_2", body="hola", language="es")
    store.sweep(
        lambda record: nudge,
        due_before=NOW - POLICY.stall_after,
        in_flight_after=NOW - timedelta(seconds=60),
    )
    assert (
        store.get_conversation(conversation_id).nudges_sent == 2
    )  # the first was skipped, not lost


def test_a_commit_that_sends_nothing_does_not_restart_the_silence_clock(store, postgres_url):
    (conversation_id,) = _silent_conversations(store, postgres_url, 1, timedelta(minutes=20))
    before = store.get_conversation(conversation_id)
    store.commit_turn(_commit(before))  # nothing goes out: the applicant is still being waited on
    assert store.get_conversation(conversation_id).pending_since == before.pending_since
    again = store.get_conversation(conversation_id)
    store.commit_turn(_commit(again, outbound=_out(again, "question")))  # a question restarts it
    assert store.get_conversation(conversation_id).pending_since > before.pending_since  # type: ignore[operator]


def test_a_sweep_skips_a_conversation_another_worker_holds_instead_of_waiting(store, postgres_url):
    held, free = _silent_conversations(store, postgres_url, 2, timedelta(minutes=20))
    done: list[list] = []
    with psycopg.connect(postgres_url) as other, other.transaction():
        other.execute("SELECT 1 FROM conversations WHERE id = %s FOR UPDATE", (held,))
        sweeper = threading.Thread(target=lambda: done.append(_sweep(store)))
        sweeper.start()
        sweeper.join(timeout=5)  # a sweep that waits for the lock would still be here
        finished = not sweeper.is_alive()
    sweeper.join()
    assert finished, "the sweep waited for a lock held by another worker"
    assert [conversation_id for conversation_id, _ in done[0]] == [free]
