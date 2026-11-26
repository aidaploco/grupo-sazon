"""The harness's silence helper drives the real sweeper on one conversation."""

from datetime import timedelta

import psycopg
from evals.silence import go_quiet

from sazon_screening.core.states import State
from tests.store.test_store import _commit, _out


def _consenting_conversation(store, url):
    record = store.create_conversation(channel="console", market="es")
    store.commit_turn(_commit(record, new_state=State.IN_PROGRESS, outbound=_out(record, "o")))
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("UPDATE conversations SET consented_at = now() WHERE id = %s", (record.id,))
    return record.id


def test_an_applicant_who_goes_quiet_for_good_is_abandoned_after_two_reminders(store, postgres_url):
    conversation_id = _consenting_conversation(store, postgres_url)
    reminders = go_quiet(store, postgres_url, conversation_id, for_good=True)
    record = store.get_conversation(conversation_id)
    assert record.state is State.ABANDONED and record.outcome_reason is not None
    assert record.outcome_reason.value == "silence" and len(reminders) == 2


def test_an_applicant_who_goes_quiet_for_a_while_is_stalled_with_one_reminder(store, postgres_url):
    conversation_id = _consenting_conversation(store, postgres_url)
    reminders = go_quiet(store, postgres_url, conversation_id, for_good=False)
    assert store.get_conversation(conversation_id).state is State.STALLED
    assert len(reminders) == 1 and "?" not in reminders[0].replace("¿", "")


def test_going_quiet_touches_only_its_own_conversation(store, postgres_url):
    mine = _consenting_conversation(store, postgres_url)
    theirs = _consenting_conversation(store, postgres_url)
    with psycopg.connect(postgres_url, autocommit=True) as conn:
        conn.execute(
            "UPDATE conversations SET pending_since = now() - %s WHERE id = %s",
            (timedelta(days=9), theirs),  # long overdue: a plain sweep would take it
        )
    go_quiet(store, postgres_url, mine, for_good=True)
    assert store.get_conversation(theirs).state is State.IN_PROGRESS  # untouched
