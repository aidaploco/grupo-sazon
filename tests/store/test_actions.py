"""Recruiter actions on a real Postgres: one audit row each, a replay changes nothing."""

import json
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest

from sazon_screening.adapters.store_pg import ActionRefused
from sazon_screening.core.models import Field, FieldStatus, FieldValue
from tests.behaviour.test_loop import ANSWERS, LoopChat, save
from tests.fakes import reply


def _finished(store, state: str = "qualified"):
    """A consented conversation that has ended in `state`, with a few answers saved."""
    chat = LoopChat(store)
    for field, said in ANSWERS[:3]:
        chat.say(said, [save(field, said)], reply("Siguiente.", "wrong"))
    chat.execute("UPDATE conversations SET state = %s WHERE id = %s", (state, chat.id))
    return chat


def _city(value: str) -> FieldValue:
    return FieldValue(value=value, status=FieldStatus.VALID, raw=value, edited_by="recruiter")


def _do(store, chat, action="advance", request_id=None, **extra):
    if action == "override":
        extra.setdefault("reason", "typo in the chat")
    return store.apply_action(
        chat.id, request_id=request_id or uuid4().hex, action=action, actor="recruiter", **extra
    )


def _audit(store, chat):
    return store.conversation_audit(chat.id)


def test_advancing_records_the_decision_beside_the_state_and_writes_one_audit_row(store):
    chat = _finished(store)
    done = _do(store, chat)
    record = store.get_conversation(chat.id)
    assert done == {"replayed": False, "disposition": "advanced"}
    assert (record.disposition, record.state.value) == ("advanced", "qualified")
    (event,) = _audit(store, chat)
    assert (event["action"], event["actor"]) == ("advance", "recruiter")
    assert event["detail"] == {"from": None, "to": "advanced"}


def test_a_disqualified_candidate_can_be_advanced_and_stays_disqualified(store):
    chat = _finished(store, "disqualified")
    _do(store, chat)
    record = store.get_conversation(chat.id)
    assert (record.disposition, record.state.value) == ("advanced", "disqualified")


def test_replaying_a_request_changes_nothing(store):
    chat = _finished(store)
    first = _do(store, chat, request_id="req-0001-abcd")
    before = store.get_conversation(chat.id)
    again = _do(store, chat, request_id="req-0001-abcd")
    assert again == {"replayed": True, "disposition": first["disposition"]}
    assert store.get_conversation(chat.id) == before  # version and all
    assert len(_audit(store, chat)) == 1


def test_a_replayed_override_adds_no_second_history_row(store):
    chat = _finished(store)
    _do(store, chat, "override", "req-0002-abcd", field=Field.CITY, value=_city("Madrid"))
    _do(store, chat, "override", "req-0002-abcd", field=Field.CITY, value=_city("Madrid"))
    rows = [h for h in store.field_history(chat.id) if h["source"] == "recruiter"]
    assert len(rows) == 1 and len(_audit(store, chat)) == 1


def test_the_same_request_arriving_at_once_is_applied_once(store):
    chat = _finished(store)
    version = store.get_conversation(chat.id).version
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: _do(store, chat, request_id="req-0003-abcd"), range(8)))
    assert sorted(r["replayed"] for r in results) == [False] + [True] * 7
    assert len(_audit(store, chat)) == 1
    assert store.get_conversation(chat.id).version == version + 1


def test_a_request_id_used_for_something_else_is_refused_and_changes_nothing(store):
    chat = _finished(store)
    other = _finished(store)
    _do(store, chat, request_id="req-0004-abcd")
    for target, action in ((chat, "reject"), (other, "advance")):
        with pytest.raises(ActionRefused) as refused:
            _do(store, target, action, "req-0004-abcd")
        assert refused.value.code == "request_reused"
    assert store.get_conversation(chat.id).disposition == "advanced"
    assert store.get_conversation(other.id).disposition is None
    assert _audit(store, other) == []


def test_a_conversation_still_going_cannot_be_acted_on(store):
    chat = _finished(store, "in_progress")
    with pytest.raises(ActionRefused) as refused:
        _do(store, chat)
    assert refused.value.code == "not_finished"
    with pytest.raises(ActionRefused):
        _do(store, chat, "override", field=Field.CITY, value=_city("Madrid"))
    assert _audit(store, chat) == [] and store.get_conversation(chat.id).disposition is None


def test_a_conversation_without_consent_cannot_be_acted_on(store):
    chat = _finished(store)
    chat.execute("UPDATE conversations SET consented_at = NULL WHERE id = %s", (chat.id,))
    with pytest.raises(ActionRefused) as refused:
        _do(store, chat)
    assert refused.value.code == "no_consent"
    assert _audit(store, chat) == []


def test_deciding_the_same_thing_twice_with_new_requests_is_refused_and_not_audited(store):
    chat = _finished(store)
    _do(store, chat)
    with pytest.raises(ActionRefused) as refused:
        _do(store, chat)
    assert refused.value.code == "already"
    assert len(_audit(store, chat)) == 1


def test_a_recruiter_can_change_their_mind_and_both_decisions_are_on_record(store):
    chat = _finished(store)
    _do(store, chat)
    _do(store, chat, "reject")
    assert store.get_conversation(chat.id).disposition == "rejected"
    details = [e["detail"] for e in _audit(store, chat)]
    assert details == [{"from": None, "to": "advanced"}, {"from": "advanced", "to": "rejected"}]


def test_an_unknown_conversation_is_not_found(store):
    chat = _finished(store)
    with pytest.raises(KeyError):
        store.apply_action(uuid4(), request_id="req-0005-abcd", action="advance", actor="r")
    assert _audit(store, chat) == []


def test_an_override_replaces_the_answer_keeps_the_state_and_logs_who_changed_it(store):
    chat = _finished(store)
    before = store.get_conversation(chat.id)
    _do(store, chat, "override", field=Field.CITY, value=_city("Sevilla"))
    after = store.get_conversation(chat.id)
    assert after.fields[Field.CITY].value == "Sevilla"
    assert (after.state, after.version) == (before.state, before.version + 1)
    (row,) = [h for h in store.field_history(chat.id) if h["source"] == "recruiter"]
    assert (row["field"], row["outcome"], row["value"]) == ("city", "override", "Sevilla")
    (event,) = _audit(store, chat)
    assert event["detail"] == {"field": "city"}  # which field, never the value


def test_a_failure_halfway_leaves_no_decision_and_no_audit_row(store, postgres_url):
    chat = _finished(store)
    with psycopg.connect(postgres_url, autocommit=True) as conn:
        conn.execute("ALTER TABLE audit_events ADD CONSTRAINT nope CHECK (action <> 'advance')")
    try:
        with pytest.raises(psycopg.errors.CheckViolation):
            _do(store, chat)
    finally:
        with psycopg.connect(postgres_url, autocommit=True) as conn:
            conn.execute("ALTER TABLE audit_events DROP CONSTRAINT nope")
    assert store.get_conversation(chat.id).disposition is None
    assert _audit(store, chat) == []


def test_erasing_after_an_override_leaves_the_value_nowhere_in_the_audit_trail(store):
    chat = _finished(store)
    _do(store, chat, "override", field=Field.CITY, value=_city("Valladolid"))
    _do(store, chat, "advance")
    candidate_id = chat.record.candidate_id
    store.erase_candidate(candidate_id, actor="recruiter", reason="request")
    kept = json.dumps(store.audit_events(candidate_id), default=str)
    assert "Valladolid" not in kept
    assert [e["action"] for e in store.audit_events(candidate_id)] == [
        "override",
        "advance",
        "erased",
    ]


def test_an_override_needs_a_reason_and_without_one_nothing_is_written(store):
    chat = _finished(store)
    for reason in (None, "", "   "):
        with pytest.raises(ValueError):
            _do(store, chat, "override", field=Field.CITY, value=_city("Sevilla"), reason=reason)
    assert _audit(store, chat) == []
    assert [h for h in store.field_history(chat.id) if h["source"] == "recruiter"] == []


def test_the_reason_is_kept_with_the_answers_history_and_never_in_the_audit_row(store):
    chat = _finished(store)
    _do(
        store,
        chat,
        "override",
        field=Field.CITY,
        value=_city("Sevilla"),
        reason="  Called him: Sevilla ",
    )
    (row,) = [h for h in store.field_history(chat.id) if h["source"] == "recruiter"]
    assert row["reason"] == "Called him: Sevilla"
    assert "Sevilla" not in json.dumps(_audit(store, chat), default=str)
    assert store.get_conversation(chat.id).fields[Field.CITY].edited_by == "recruiter"


def test_erasing_removes_the_reason_with_the_history_it_belongs_to(store, postgres_url):
    chat = _finished(store)
    _do(store, chat, "override", field=Field.CITY, value=_city("Valladolid"), reason="phone call")
    store.erase_candidate(chat.record.candidate_id, actor="recruiter", reason="request")
    with psycopg.connect(postgres_url) as conn:
        left = conn.execute(
            "SELECT count(*) FROM field_history WHERE reason IS NOT NULL"
        ).fetchone()
    assert left is not None and left[0] == 0
    assert "phone call" not in json.dumps(store.audit_events(), default=str)
