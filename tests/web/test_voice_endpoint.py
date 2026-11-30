"""POST /api/conversations/{id}/voice: a token for a call about an existing, unfinished chat."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from livekit import api

from sazon_screening.core.ports import LoopOptions
from sazon_screening.core.turn import Deps
from sazon_screening.settings import Settings
from sazon_screening.web.app import create_app
from tests.fakes import FakeClock, ScriptedLLM, ScriptedToolLoop

KEY, SECRET = "APIkey123", "s3cret-value-that-must-stay-here-0123456789"


def client_for(store, call_open=lambda *_: False, **overrides) -> TestClient:
    values = {
        "database_url": "postgresql://x/y",
        "livekit_url": "wss://example.livekit.cloud",
        "livekit_api_key": KEY,
        "livekit_api_secret": SECRET,
        "deepgram_api_key": "dg-key",
    }
    settings = Settings(**(values | overrides))  # type: ignore[arg-type]
    deps = Deps(
        store, ScriptedLLM(), FakeClock(), tool_llm=ScriptedToolLoop(), loop_options=LoopOptions()
    )
    return TestClient(create_app(deps, store, settings, call_open=call_open))


def start(client: TestClient) -> str:
    return client.post("/api/conversations", json={"language": "en"}).json()["id"]


def test_a_chat_gets_a_token_bound_to_it(store):
    client = client_for(store)
    cid = start(client)
    res = client.post(f"/api/conversations/{cid}/voice")
    assert res.status_code == 200
    body = res.json()
    assert set(body) == {"url", "room", "token"}
    claims = api.TokenVerifier(KEY, SECRET).verify(body["token"])
    assert claims.room_config is not None and cid in claims.room_config.agents[0].metadata
    assert SECRET not in res.text and KEY not in res.text.replace(body["token"], "")


def test_an_unknown_conversation_is_not_found(store):
    assert client_for(store).post(f"/api/conversations/{uuid4()}/voice").status_code == 404


def test_a_finished_conversation_cannot_start_a_call(store):
    client = client_for(store)
    cid = start(client)
    client.post(f"/api/conversations/{cid}/messages", json={"text": "no", "client_id": uuid4().hex})
    assert client.get(f"/api/conversations/{cid}").json()["done"]
    assert client.post(f"/api/conversations/{cid}/voice").status_code == 409


@pytest.mark.parametrize(
    "missing", [{"livekit_url": None}, {"livekit_api_secret": None}, {"deepgram_api_key": None}]
)
def test_without_voice_keys_the_server_says_so(store, missing):
    client = client_for(store, **missing)
    cid = start(client)
    assert client.post(f"/api/conversations/{cid}/voice").status_code == 503


def test_the_chat_says_whether_a_call_is_on_offer(store):
    on = client_for(store)
    off = client_for(store, livekit_url=None)
    no_speech = client_for(store, deepgram_api_key=None)  # a call nobody could answer
    assert on.get(f"/api/conversations/{start(on)}").json()["voice"] is True
    assert off.get(f"/api/conversations/{start(off)}").json()["voice"] is False
    assert no_speech.get(f"/api/conversations/{start(no_speech)}").json()["voice"] is False


def test_the_recruiter_list_says_which_conversations_were_spoken(store):
    client = client_for(store)
    typed, called = start(client), start(client)
    store.record_inbound(UUID(called), "voice", "k1", "yes")  # something heard on a call
    items = {i["id"]: i for i in client.get("/api/recruiter/conversations").json()["items"]}
    assert items[typed]["voice"] is False and items[called]["voice"] is True
    detail = client.get(f"/api/recruiter/conversations/{called}").json()
    assert detail["conversation"]["voice"] is True


def test_a_second_call_about_the_same_chat_is_refused(store):
    client = client_for(store, call_open=lambda *_: True)
    cid = start(client)
    res = client.post(f"/api/conversations/{cid}/voice")
    assert res.status_code == 409 and "already" in res.json()["detail"]


def test_the_daily_cap_stops_further_calls(store):
    client = client_for(store, voice_daily_cap=2)
    cid = start(client)
    assert [client.post(f"/api/conversations/{cid}/voice").status_code for _ in range(3)] == [
        200,
        200,
        429,
    ]


def test_a_server_without_voice_does_not_even_ask_livekit(store):
    asked = []
    client = client_for(store, call_open=lambda *a: asked.append(a) or False, livekit_url=None)
    cid = start(client)
    assert client.post(f"/api/conversations/{cid}/voice").status_code == 503 and asked == []


def test_the_recruiter_pages_cope_with_lines_the_voice_said_on_its_own(store):
    client = client_for(store)
    cid = start(client)
    store.record_spoken(UUID(cid), "Are you still there?", "still_there", "en")
    store.record_spoken(
        UUID(cid), "I can't hear you, so I'll end the call here.", "silent_goodbye", "en"
    )
    detail = client.get(f"/api/recruiter/conversations/{cid}")
    assert detail.status_code == 200
    bodies = [m["text"] for m in detail.json()["messages"]]
    assert (
        "Are you still there?" in bodies
        and "I can't hear you, so I'll end the call here." in bodies
    )
    assert client.get(f"/api/recruiter/conversations/{cid}/trace").status_code == 200
    assert client.get(f"/api/conversations/{cid}").status_code == 200
