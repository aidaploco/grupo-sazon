"""The daily cap on calls, counted in the database."""

import psycopg

from sazon_screening.core.models import Market


def test_the_cap_counts_calls_started_today(store):
    a = store.create_conversation(channel="web", market="es")
    b = store.create_conversation(channel="web", market="es")
    assert [store.start_voice_call(a.id, 2), store.start_voice_call(b.id, 2)] == [True, True]
    assert store.start_voice_call(a.id, 2) is False  # the day's two are used up


def test_an_erased_candidate_takes_their_call_rows_with_them(store, postgres_url):
    market: Market = "es"
    c = store.create_conversation(channel="web", market=market)
    store.start_voice_call(c.id, 10)
    store.erase_candidate(c.candidate_id, actor="test", reason="test")
    with psycopg.connect(postgres_url) as conn:
        left = conn.execute(
            "SELECT count(*) FROM voice_calls WHERE conversation_id = %s", (c.id,)
        ).fetchone()
    assert left is not None and left[0] == 0


def test_a_spoken_line_is_kept_in_the_transcript(store):
    c = store.create_conversation(channel="web", market="es")
    store.record_spoken(
        c.id, "Sure. Let me pass you to my Spanish-speaking colleague.", "handover_out", "en"
    )
    spoken = [m for m in store.all_messages(c.id) if m.direction == "out"]
    assert spoken and spoken[-1].line_id == "handover_out" and spoken[-1].language == "en"
