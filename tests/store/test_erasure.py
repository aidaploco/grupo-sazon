"""Erasure and retention, on a real Postgres: everything goes, one audit event stays."""

import json
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from sazon_screening.adapters.clock import SystemClock
from sazon_screening.worker import run_retention
from tests.behaviour.test_loop import ANSWERS, LoopChat, save
from tests.fakes import reply

PHONE = "+34600111222"
TABLES = ("messages", "field_history", "transitions", "turn_traces", "conversations")


def _candidate(store, *, phone: str | None = None):
    """A candidate with a real conversation: messages, answers, history, transitions, traces."""
    chat = LoopChat(store)
    for field, said in ANSWERS[:3]:
        chat.say(said, [save(field, said)], reply("Siguiente.", "wrong"))
    if phone:
        chat.execute(
            "UPDATE candidates SET phone_e164 = %s WHERE id = %s",
            (phone, chat.record.candidate_id),
        )
    return chat


def _counts(url: str, candidate_id) -> dict[str, int]:
    mine = "SELECT id FROM conversations WHERE candidate_id = %s"
    with psycopg.connect(url) as conn:
        out = {
            t: conn.execute(
                f"SELECT count(*) FROM {t} WHERE conversation_id IN ({mine})",  # type: ignore[arg-type]
                (candidate_id,),
            ).fetchone()[0]  # type: ignore[index]
            for t in TABLES[:-1]
        }
        out["conversations"] = conn.execute(
            "SELECT count(*) FROM conversations WHERE candidate_id = %s", (candidate_id,)
        ).fetchone()[0]  # type: ignore[index]
        out["candidates"] = conn.execute(
            "SELECT count(*) FROM candidates WHERE id = %s", (candidate_id,)
        ).fetchone()[0]  # type: ignore[index]
    return out


def _age(url: str, candidate_id, days: float, *, messages: bool = True) -> None:
    """Make a candidate's whole history `days` old."""
    then = datetime.now(UTC) - timedelta(days=days)
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("UPDATE candidates SET created_at = %s WHERE id = %s", (then, candidate_id))
        conn.execute(
            "UPDATE conversations SET started_at = %s, ended_at = NULL WHERE candidate_id = %s",
            (then, candidate_id),
        )
        if messages:
            conn.execute(
                "UPDATE messages SET created_at = %s WHERE conversation_id IN "
                "(SELECT id FROM conversations WHERE candidate_id = %s)",
                (then, candidate_id),
            )


# --- erase ----------------------------------------------------------------------------------


def test_erasing_a_candidate_removes_every_row_and_leaves_exactly_one_audit_event(
    store, postgres_url
):
    chat = _candidate(store, phone=PHONE)
    bystander = _candidate(store)
    candidate_id = chat.record.candidate_id
    before = _counts(postgres_url, candidate_id)
    assert all(n > 0 for n in before.values()), before  # the test starts from a full history
    untouched = _counts(postgres_url, bystander.record.candidate_id)

    removed = store.erase_candidate(candidate_id, actor="recruiter", reason="request")

    assert _counts(postgres_url, candidate_id) == dict.fromkeys(before, 0)
    assert _counts(postgres_url, bystander.record.candidate_id) == untouched
    assert removed is not None and removed["messages"] == before["messages"]
    events = store.audit_events(candidate_id)
    assert len(events) == 1
    assert (events[0]["action"], events[0]["actor"]) == ("erased", "recruiter")
    assert events[0]["detail"] == {"reason": "request", "removed": removed}


def test_the_audit_event_holds_no_text_phone_or_name(store):
    chat = _candidate(store, phone=PHONE)
    words = [m.body for m in store.all_messages(chat.id)]
    candidate_id = chat.record.candidate_id
    store.erase_candidate(candidate_id, actor="recruiter", reason="request")
    kept = json.dumps(store.audit_events(candidate_id), default=str)
    assert PHONE not in kept and "Marta" not in kept
    assert not any(w and w in kept for w in words)


def test_erasing_twice_leaves_one_event_and_the_second_finds_nobody(store):
    candidate_id = _candidate(store).record.candidate_id
    assert store.erase_candidate(candidate_id, actor="a", reason="r") is not None
    assert store.erase_candidate(candidate_id, actor="a", reason="r") is None
    assert len(store.audit_events(candidate_id)) == 1


def test_audit_events_cannot_be_edited_or_deleted(store, postgres_url):
    candidate_id = _candidate(store).record.candidate_id
    store.erase_candidate(candidate_id, actor="a", reason="r")
    with psycopg.connect(postgres_url, autocommit=True) as conn:
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("UPDATE audit_events SET actor = 'someone else'")
        with pytest.raises(psycopg.errors.RaiseException, match="append-only"):
            conn.execute("DELETE FROM audit_events")
    assert len(store.audit_events(candidate_id)) == 1


def test_a_failure_part_way_removes_nothing(store, postgres_url):
    chat = _candidate(store)
    candidate_id = chat.record.candidate_id
    before = _counts(postgres_url, candidate_id)
    with psycopg.connect(postgres_url, autocommit=True) as conn:  # the last step cannot be written
        conn.execute(
            "CREATE FUNCTION refuse() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'no audit'; END $$"
        )
        conn.execute(
            "CREATE TRIGGER refuse_insert BEFORE INSERT ON audit_events "
            "FOR EACH ROW EXECUTE FUNCTION refuse()"
        )
    try:
        with pytest.raises(psycopg.errors.RaiseException, match="no audit"):
            store.erase_candidate(candidate_id, actor="a", reason="r")
    finally:
        with psycopg.connect(postgres_url, autocommit=True) as conn:
            conn.execute("DROP TRIGGER refuse_insert ON audit_events")
            conn.execute("DROP FUNCTION refuse()")
    assert _counts(postgres_url, candidate_id) == before  # all of it, or none of it
    assert store.audit_events(candidate_id) == []


def test_a_message_that_arrives_for_an_erased_conversation_fails_cleanly(store):
    from sazon_screening.core.turn import handle_turn

    chat = _candidate(store)
    store.erase_candidate(chat.record.candidate_id, actor="a", reason="r")
    with pytest.raises(psycopg.errors.ForeignKeyViolation):  # the API turns this into a 404
        handle_turn(chat.deps, chat.id, "hola", "late-1")


# --- retention ------------------------------------------------------------------------------


def test_retention_erases_a_candidate_idle_past_the_period_and_keeps_a_recent_one(
    store, postgres_url
):
    old_id = _candidate(store).record.candidate_id
    recent_id = _candidate(store).record.candidate_id
    _age(postgres_url, old_id, 200)
    _age(postgres_url, recent_id, 20)
    assert run_retention(store, SystemClock(), retention_days=180) == [old_id]
    assert _counts(postgres_url, old_id)["conversations"] == 0
    assert _counts(postgres_url, recent_id)["messages"] > 0
    (event,) = store.audit_events(old_id)
    assert (event["actor"], event["detail"]["reason"]) == ("worker", "retention")
    assert store.audit_events(recent_id) == []


def test_a_candidate_who_came_back_is_kept_whole_even_if_the_first_application_is_old(
    store, postgres_url
):
    chat = _candidate(store)
    candidate_id = chat.record.candidate_id
    _age(postgres_url, candidate_id, 400)
    again = store.create_conversation(channel="console", market="es", phone_e164=None)
    with psycopg.connect(postgres_url, autocommit=True) as conn:  # the same person applies again
        conn.execute(
            "UPDATE conversations SET candidate_id = %s WHERE id = %s", (candidate_id, again.id)
        )
    before = _counts(postgres_url, candidate_id)
    cutoff = datetime.now(UTC) - timedelta(days=180)
    assert store.expired_candidates(cutoff) == []  # not even a candidate for expiry
    assert run_retention(store, SystemClock(), retention_days=180) == []
    assert (
        _counts(postgres_url, candidate_id) == before
    )  # the old conversation stays with the new one


def test_an_old_conversation_with_a_recent_message_is_not_expired(store, postgres_url):
    chat = _candidate(store)
    _age(postgres_url, chat.record.candidate_id, 300, messages=False)  # the messages stay recent
    assert store.expired_candidates(datetime.now(UTC) - timedelta(days=180)) == []
    assert run_retention(store, SystemClock(), retention_days=180) == []


def test_a_candidate_who_returns_between_the_lookup_and_the_erase_is_left_alone(
    store, postgres_url, monkeypatch
):
    chat = _candidate(store)  # recent: the lookup below is stale on purpose
    candidate_id = chat.record.candidate_id
    monkeypatch.setattr(store, "expired_candidates", lambda before, limit=100: [candidate_id])
    before = _counts(postgres_url, candidate_id)
    assert store.purge_expired(datetime.now(UTC) - timedelta(days=180)) == []
    assert _counts(postgres_url, candidate_id) == before and store.audit_events(candidate_id) == []


def test_one_candidate_that_cannot_be_purged_does_not_stop_the_rest(
    store, postgres_url, monkeypatch
):
    first_id = _candidate(store).record.candidate_id
    second_id = _candidate(store).record.candidate_id
    for candidate_id in (first_id, second_id):
        _age(postgres_url, candidate_id, 200)
    real = store._erase  # pyright: ignore[reportPrivateUsage]

    def flaky(conn, candidate_id, **kwargs):
        if candidate_id == first_id:
            raise RuntimeError("boom")
        return real(conn, candidate_id, **kwargs)

    monkeypatch.setattr(store, "_erase", flaky)
    assert store.purge_expired(datetime.now(UTC) - timedelta(days=180)) == [second_id]
    assert _counts(postgres_url, first_id)["conversations"] == 1
