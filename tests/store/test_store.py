import threading
import uuid
from datetime import datetime

import psycopg
import pytest

from sazon_screening.adapters.store_pg import migrate
from sazon_screening.core.models import (
    Field,
    FieldStatus,
    FieldValue,
    FieldWrite,
    OutboundMessage,
    TurnCommit,
)
from sazon_screening.core.states import TERMINAL, IllegalTransition, Reason, State


def _commit(record, **overrides) -> TurnCommit:
    base = {
        "conversation_id": record.id,
        "expected_state": record.state,
        "expected_version": record.version,
        "language": "es",
        "reask_counts": {},
    }
    return TurnCommit(**{**base, **overrides})


def _out(record, key, body="hola"):
    return OutboundMessage(
        body=body, line_id="opening", language="es", delivery_key=f"{record.id}:{key}"
    )


def _write(field, value, raw="x"):
    return FieldWrite(
        field=field,
        value=FieldValue(value=value, status=FieldStatus.VALID, raw=raw),
        outcome="ok",
    )


def test_migrate_twice_applies_once(postgres_url):
    migrate(postgres_url)
    assert migrate(postgres_url) == []
    with psycopg.connect(postgres_url) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM schema_migrations")]
    assert names.count("001_init.sql") == 1 and names.count("002_message_turn_index.sql") == 1
    assert names.count("003_turn_traces.sql") == 1


def test_state_check_constraint_matches_the_enum(postgres_url, store):
    with psycopg.connect(postgres_url) as conn:
        definition = conn.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'conversations'::regclass AND contype = 'c' "
            "AND pg_get_constraintdef(oid) LIKE '%state%'"
        ).fetchone()
    assert definition
    assert all(f"'{s.value}'" in definition[0] for s in State)


def test_create_and_get_conversation(store):
    record = store.create_conversation(channel="console", market="es")
    assert (record.state, record.version, record.fields) == (State.NEW, 0, {})
    assert store.get_conversation(record.id) == record


def test_the_same_phone_reuses_the_candidate(store):
    a = store.create_conversation(channel="web", market="es", phone_e164="+34600111222")
    b = store.create_conversation(channel="web", market="es", phone_e164="+34600111222")
    assert a.candidate_id == b.candidate_id
    assert a.id != b.id  # reapplying opens a new conversation


def test_commit_writes_everything_in_one_go(store):
    record = store.create_conversation(channel="console", market="es")
    inbound = store.record_inbound(record.id, "console", "m1", "hola")
    result = store.commit_turn(
        _commit(
            record,
            new_state=State.IN_PROGRESS,
            trigger="opening",
            pending_field="licence",
            field_writes=[_write(Field.CITY, "Madrid", raw="madrid")],
            inbound_message_id=inbound.message_id,
            outbound=_out(record, "turn:1"),
        )
    )
    assert result.ok and result.record
    assert result.record.state is State.IN_PROGRESS
    assert result.record.version == 1
    assert result.record.pending_field == "licence"
    assert result.record.pending_since is not None
    assert result.record.fields[Field.CITY].value == "Madrid"

    messages = store.recent_messages(record.id)
    assert [(m.direction, m.turn) for m in messages] == [("in", 1), ("out", 1)]
    assert messages[0].processed_at is not None
    with psycopg.connect(store._pool.conninfo) as conn:  # noqa: SLF001
        assert conn.execute("SELECT count(*) FROM transitions").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM field_history").fetchone() == (1,)


def test_losing_the_race_writes_nothing(store):
    record = store.create_conversation(channel="console", market="es")
    first = store.commit_turn(_commit(record, new_state=State.IN_PROGRESS))
    assert first.ok
    # A second turn that started from the same version must not overwrite the first.
    stale = store.commit_turn(
        _commit(
            record,
            new_state=State.IN_PROGRESS,
            field_writes=[_write(Field.CITY, "Madrid")],
            outbound=_out(record, "turn:9"),
        )
    )
    assert not stale.ok
    after = store.get_conversation(record.id)
    assert (after.state, after.version, after.fields) == (State.IN_PROGRESS, 1, {})
    assert store.recent_messages(record.id) == []


def test_a_terminal_conversation_cannot_be_moved(store):
    record = store.create_conversation(channel="console", market="es")
    state = store.commit_turn(_commit(record, new_state=State.IN_PROGRESS)).record
    assert state
    ended = store.commit_turn(
        _commit(
            state,
            new_state=State.DISQUALIFIED,
            outcome_reason=Reason.NO_LICENCE,
        )
    ).record
    assert ended and ended.state in TERMINAL and ended.ended_at is not None
    assert ended.outcome_reason is Reason.NO_LICENCE
    # Same version and an expected state that no longer holds.
    late = store.commit_turn(_commit(state, field_writes=[_write(Field.CITY, "Madrid")]))
    assert not late.ok
    # And a stale caller that knows the state is terminal is stopped by the table.
    with pytest.raises(IllegalTransition):
        store.commit_turn(_commit(ended, new_state=State.IN_PROGRESS))


def test_illegal_transitions_never_reach_sql(store):
    record = store.create_conversation(channel="console", market="es")
    with pytest.raises(IllegalTransition):
        store.commit_turn(_commit(record, new_state=State.QUALIFIED))  # new -> qualified
    assert store.get_conversation(record.id).version == 0


def test_fields_merge_across_turns(store):
    record = store.create_conversation(channel="console", market="es")
    one = store.commit_turn(
        _commit(record, new_state=State.IN_PROGRESS, field_writes=[_write(Field.CITY, "Madrid")])
    ).record
    assert one
    two = store.commit_turn(
        _commit(one, field_writes=[_write(Field.LICENCE, True)], reask_counts={"licence": 1})
    ).record
    assert two
    assert set(two.fields) == {Field.CITY, Field.LICENCE}
    assert two.reask_counts == {"licence": 1}


def test_a_correction_appends_history_and_keeps_the_old_value(store):
    record = store.create_conversation(channel="console", market="es")
    one = store.commit_turn(
        _commit(record, new_state=State.IN_PROGRESS, field_writes=[_write(Field.CITY, "Madrid")])
    ).record
    assert one
    fix = _write(Field.CITY, "Valencia")
    fix.source = "correction"
    store.commit_turn(_commit(one, field_writes=[fix]))
    with psycopg.connect(store._pool.conninfo) as conn:  # noqa: SLF001
        rows = conn.execute(
            "SELECT value, source FROM field_history WHERE field = 'city' ORDER BY id"
        ).fetchall()
    assert rows == [("Madrid", "candidate"), ("Valencia", "correction")]


def test_duplicate_inbound_is_reported_not_reinserted(store):
    record = store.create_conversation(channel="console", market="es")
    first = store.record_inbound(record.id, "console", "m1", "hola")
    again = store.record_inbound(record.id, "console", "m1", "hola")
    assert not first.duplicate and again.duplicate
    assert again.message_id == first.message_id and again.turn == first.turn
    assert not again.processed and again.stored_reply is None


def test_a_processed_duplicate_returns_the_stored_reply(store):
    record = store.create_conversation(channel="console", market="es")
    inbound = store.record_inbound(record.id, "console", "m1", "hola")
    store.commit_turn(
        _commit(
            record,
            new_state=State.IN_PROGRESS,
            inbound_message_id=inbound.message_id,
            outbound=_out(record, "turn:1", body="la respuesta"),
        )
    )
    again = store.record_inbound(record.id, "console", "m1", "hola")
    assert (again.duplicate, again.processed, again.stored_reply) == (True, True, "la respuesta")


def test_a_retried_send_is_a_noop(store):
    record = store.create_conversation(channel="console", market="es")
    one = store.commit_turn(
        _commit(record, new_state=State.IN_PROGRESS, outbound=_out(record, "nudge:1"))
    ).record
    assert one
    store.commit_turn(_commit(one, outbound=_out(record, "nudge:1")))
    assert len(store.recent_messages(record.id)) == 1


def test_history_rows_cannot_be_edited(store):
    record = store.create_conversation(channel="console", market="es")
    store.commit_turn(
        _commit(record, new_state=State.IN_PROGRESS, field_writes=[_write(Field.CITY, "Madrid")])
    )
    with psycopg.connect(store._pool.conninfo, autocommit=True) as conn:  # noqa: SLF001
        for table in ("transitions", "field_history"):
            with pytest.raises(psycopg.errors.RaiseException):
                conn.execute(f"UPDATE {table} SET id = id")  # noqa: S608


def test_two_turns_from_the_same_version_only_one_wins(store):
    record = store.create_conversation(channel="console", market="es")
    started = store.commit_turn(_commit(record, new_state=State.IN_PROGRESS)).record
    assert started
    barrier = threading.Barrier(8)
    outcomes: list[bool] = []

    def turn(n: int) -> None:
        barrier.wait()
        result = store.commit_turn(
            _commit(started, field_writes=[_write(Field.NAME, f"Persona {n}")])
        )
        outcomes.append(result.ok)

    threads = [threading.Thread(target=turn, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert outcomes.count(True) == 1
    assert store.get_conversation(record.id).version == 2


def test_unknown_conversation_raises(store):
    with pytest.raises(KeyError):
        store.get_conversation(uuid.uuid4())


def test_two_outbound_messages_with_no_inbound_do_not_collide(store):
    # The opening and later nudges all have turn 0; only the delivery key tells them apart.
    record = store.create_conversation(channel="console", market="es")
    one = store.commit_turn(
        _commit(record, new_state=State.IN_PROGRESS, outbound=_out(record, "opening"))
    ).record
    assert one
    store.commit_turn(_commit(one, outbound=_out(record, "nudge:1", body="seguimos?")))
    assert [m.body for m in store.recent_messages(record.id)] == ["hola", "seguimos?"]


def test_a_write_that_expects_the_wrong_state_is_refused_even_with_the_right_version(store):
    # The version check usually covers this, but a caller with a stale idea of the state and a
    # current version must still be stopped: the state is part of what the write is conditional on.
    record = store.create_conversation(channel="console", market="es")  # state new, version 0
    wrong = store.commit_turn(
        _commit(
            record, expected_state=State.IN_PROGRESS, field_writes=[_write(Field.CITY, "Madrid")]
        )
    )
    assert not wrong.ok
    after = store.get_conversation(record.id)
    assert (after.state, after.version, after.fields) == (State.NEW, 0, {})


def test_a_trace_is_stored_with_the_turn_and_a_lost_race_leaves_none(store):
    record = store.create_conversation(channel="console", market="es")
    first = store.commit_turn(_commit(record, new_state=State.IN_PROGRESS))
    assert first.ok and first.record is not None
    inbound = store.record_inbound(record.id, "console", "t-1", "hola")
    trace = {"reply": "ok", "odd": {"when": datetime(2026, 1, 1)}}

    stale = store.commit_turn(  # started from the old version: refused, and no trace
        _commit(record, inbound_message_id=inbound.message_id, trace=trace)
    )
    assert not stale.ok and store.traces(record.id) == []

    fresh = store.commit_turn(
        _commit(first.record, inbound_message_id=inbound.message_id, trace=trace)
    )
    assert fresh.ok
    rows = store.traces(record.id)
    assert len(rows) == 1 and rows[0]["turn"] == inbound.turn
    assert rows[0]["message_id"] == inbound.message_id
    assert rows[0]["trace"]["reply"] == "ok"  # an odd value in a trace never fails the turn


def test_the_read_views_list_filter_and_count(store):
    a = store.create_conversation(channel="web", market="es")
    b = store.create_conversation(channel="web", market="mx")
    store.commit_turn(_commit(b, new_state=State.IN_PROGRESS))
    assert {r.id for r in store.list_conversations()} == {a.id, b.id}
    assert [r.id for r in store.list_conversations("in_progress")] == [b.id]
    assert store.state_counts() == {"new": 1, "in_progress": 1}
    assert [t["to_state"] for t in store.transitions(b.id)] == ["in_progress"]
