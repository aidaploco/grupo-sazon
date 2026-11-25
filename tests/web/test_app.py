"""The web app, driven through FastAPI's test client with the scripted model and a real Postgres."""

import json
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from sazon_screening.core.models import Field
from sazon_screening.core.ports import LoopOptions
from sazon_screening.core.turn import Deps
from sazon_screening.web.app import MAX_MESSAGE_CHARS, create_app
from tests.behaviour.test_loop import save
from tests.fakes import FakeClock, ScriptedLLM, ScriptedToolLoop, reply


class Site:
    def __init__(self, store) -> None:
        self.store = store
        self.llm = ScriptedLLM()
        self.loop = ScriptedToolLoop()
        deps = Deps(store, self.llm, FakeClock(), tool_llm=self.loop, loop_options=LoopOptions())
        self.client = TestClient(create_app(deps, store))

    def start(self, market: str = "es") -> str:
        res = self.client.post(f"/start?market={market}", follow_redirects=False)
        assert res.status_code == 303
        return res.headers["location"].removeprefix("/c/")

    def say(self, cid: str, text: str, client_id: str | None = None):
        return self.client.post(
            f"/c/{cid}/message", json={"text": text, "client_id": client_id or uuid4().hex}
        )


@pytest.fixture
def site(store):
    return Site(store)


def _licence_turn(site: Site, cid: str):
    site.say(cid, "sí")  # consent, judged in code
    site.loop.script.append(
        (
            [save(Field.LICENCE, "sí, tengo carnet")],
            reply("¡Genial! ¿En qué ciudad vives?", "city"),
        )
    )
    return site.say(cid, "sí, tengo carnet")


def test_start_page_and_chat_page_show_the_opening(site):
    assert "Empezar" in site.client.get("/").text
    cid = site.start()
    page = site.client.get(f"/c/{cid}")
    assert page.status_code == 200
    assert "Hola" in page.text or "¡" in page.text  # the canonical opening is rendered
    assert 'data-done="false"' in page.text


def test_unknown_market_and_unknown_conversation_are_refused(site):
    assert site.client.post("/start?market=fr").status_code == 400
    assert site.client.get(f"/c/{uuid4()}").status_code == 404
    assert site.say(str(uuid4()), "hola").status_code == 404


def test_a_chat_turn_returns_only_the_reply_state_and_done(site):
    cid = site.start()
    res = _licence_turn(site, cid)
    assert res.json() == {
        "reply": "¡Genial! ¿En qué ciudad vives?",
        "done": False,
        "state": "in_progress",
    }  # no stats, no trace, nothing about the model


def test_the_same_client_id_is_a_retry_and_does_not_run_the_model_twice(site):
    cid = site.start()
    site.say(cid, "sí")
    site.loop.script.append(
        ([save(Field.LICENCE, "sí, tengo carnet")], reply("¿En qué ciudad vives?", "city"))
    )
    first = site.say(cid, "sí, tengo carnet", client_id="retry-me-0001")
    again = site.say(cid, "sí, tengo carnet", client_id="retry-me-0001")
    assert first.json()["reply"] == again.json()["reply"] == "¿En qué ciudad vives?"
    assert site.loop.script == []  # one script entry, consumed once


def test_the_same_client_id_in_two_conversations_does_not_collide(site):
    a, b = site.start(), site.start()
    ra = site.say(a, "sí", client_id="same-id-000001")
    rb = site.say(b, "no, gracias", client_id="same-id-000001")
    assert ra.status_code == rb.status_code == 200
    assert ra.json()["reply"] != rb.json()["reply"]  # b got its own answer, not a's stored one
    assert site.store.get_conversation(UUID(b)).consented_at is None


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"text": "   ", "client_id": "abcdefgh1"}, 422),
        ({"text": "x" * (MAX_MESSAGE_CHARS + 1), "client_id": "abcdefgh1"}, 422),
        ({"text": "hola", "client_id": "bad id!"}, 422),
        ({"text": "hola"}, 422),
        ({"text": "hola", "client_id": "abcdefgh1", "extra": 1}, 422),
    ],
)
def test_bad_messages_are_refused_before_the_agent_sees_them(site, payload, status):
    cid = site.start()
    assert site.client.post(f"/c/{cid}/message", json=payload).status_code == status
    assert site.store.all_messages(UUID(cid))[-1].direction == "out"  # only the opening


def test_every_response_carries_a_request_id(site):
    res = site.client.get("/")
    assert len(res.headers["x-request-id"]) >= 8
    mine = site.client.get("/", headers={"x-request-id": "abcdef123456"})
    assert mine.headers["x-request-id"] == "abcdef123456"
    hostile = site.client.get("/", headers={"x-request-id": "a b\r\nc"})
    assert hostile.headers["x-request-id"] != "a b\r\nc"


def test_a_closed_conversation_reports_done(site):
    cid = site.start()
    site.say(cid, "sí")
    site.loop.script.append(([save(Field.LICENCE, "no tengo carnet")], reply("Entiendo.", None)))
    res = site.say(cid, "no tengo carnet")
    assert res.json()["done"] is True and res.json()["state"] == "disqualified"
    again = site.say(cid, "espera")
    assert again.json()["done"] is True
    assert 'data-done="true"' in site.client.get(f"/c/{cid}").text


# --- the behind-the-scenes record ---------------------------------------------


def test_a_trace_is_stored_with_each_turn_including_consent(site):
    cid = site.start()
    _licence_turn(site, cid)
    traces = site.store.traces(UUID(cid))
    assert [t["turn"] for t in traces] == [1, 2]
    consent, loop = traces[0]["trace"], traces[1]["trace"]
    assert consent["stats"]["mode"] == "consent"
    assert loop["stats"]["mode"] == "loop"
    assert loop["state_before"] == loop["state_after"] == "in_progress"
    assert loop["pending_before"][0] == "licence" and loop["pending_after"][0] == "city"
    assert loop["writes"][0]["field"] == "licence" and loop["writes"][0]["value"] is True
    name, args, result = loop["stats"]["tool_calls"][0]
    assert name == "save_answer" and args["field"] == "licence" and "accepted" in result
    assert loop["stats"]["reply_source"] == "model"
    assert traces[1]["message_id"] is not None


def test_trace_page_shows_what_the_model_asked_and_what_code_did(site):
    cid = site.start()
    _licence_turn(site, cid)
    html = site.client.get(f"/recruiter/{cid}/trace").text
    assert "save_answer" in html and "accepted" in html
    assert "model</span>" in html and "Turn 2" in html
    fragment = site.client.get(f"/recruiter/{cid}/trace?fragment=true").text
    assert "<html" not in fragment and "save_answer" in fragment


def test_a_fixed_line_is_labelled_with_why(site):
    cid = site.start()
    site.say(cid, "sí")
    site.loop.script.append(([], reply("¡Te garantizo el trabajo!", "licence")))
    site.say(cid, "hola")
    html = site.client.get(f"/recruiter/{cid}/trace").text
    assert "fixed line" in html and "gate" in html


# --- recruiter views ------------------------------------------------------------


def test_recruiter_list_filters_by_state_and_rejects_unknown_states(site):
    a, b = site.start(), site.start()
    site.say(b, "sí")
    site.loop.script.append(([save(Field.LICENCE, "no tengo carnet")], reply("Entiendo.", None)))
    site.say(b, "no tengo carnet")
    everything = site.client.get("/recruiter").text
    assert a in everything and b in everything
    only = site.client.get("/recruiter?state=disqualified").text
    assert b in only and a not in only
    assert site.client.get("/recruiter?state=banana").status_code == 400


def test_recruiter_detail_shows_summary_transcript_and_timeline(site):
    cid = site.start()
    _licence_turn(site, cid)
    html = site.client.get(f"/recruiter/{cid}").text
    assert "Driver&#39;s licence" in html and "Yes" in html
    assert "sí, tengo carnet" in html  # transcript
    assert "licence" in html and "new → in_progress" in html  # timeline
    assert site.client.get(f"/recruiter/{uuid4()}").status_code == 404


def test_candidate_words_are_escaped_everywhere_they_are_shown(site):
    cid = site.start()
    attack = "<script>alert(1)</script>"
    site.say(cid, "sí")
    site.loop.script.append(([], reply("¿Tienes carnet?", "licence")))
    site.say(cid, attack)
    for path in (f"/c/{cid}", f"/recruiter/{cid}", f"/recruiter/{cid}/trace"):
        html = site.client.get(path).text
        assert attack not in html, path
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in site.client.get(f"/c/{cid}").text


def test_the_trace_json_is_plain_data(site):
    cid = site.start()
    _licence_turn(site, cid)
    trace = site.store.traces(UUID(cid))[1]["trace"]
    json.dumps(trace)  # it round-tripped through jsonb, so it is serialisable by construction
