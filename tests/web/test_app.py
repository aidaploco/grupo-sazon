"""The JSON API, driven through FastAPI's test client with the scripted model and a real Postgres."""

import json
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from sazon_screening.core.models import Field, FieldStatus, FieldValue
from sazon_screening.core.ports import LoopOptions
from sazon_screening.core.turn import Deps
from sazon_screening.web.app import MAX_MESSAGE_CHARS, MAX_REASON_CHARS, create_app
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
        res = self.client.post("/api/conversations", json={"market": market})
        assert res.status_code == 201
        return res.json()["id"]

    def say(self, cid: str, text: str, client_id: str | None = None):
        return self.client.post(
            f"/api/conversations/{cid}/messages",
            json={"text": text, "client_id": client_id or uuid4().hex},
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


def test_starting_a_chat_returns_the_opening(site):
    res = site.client.post("/api/conversations", json={"market": "mx"})
    data = res.json()
    assert res.status_code == 201 and data["state"] == "in_progress" and data["done"] is False
    assert [m["role"] for m in data["messages"]] == ["agent"]  # the canonical opening
    again = site.client.get(f"/api/conversations/{data['id']}").json()
    assert again["messages"][0]["text"] == data["messages"][0]["text"]


def test_unknown_market_and_unknown_conversation_are_refused(site):
    assert site.client.post("/api/conversations", json={"market": "fr"}).status_code == 422
    assert site.client.get(f"/api/conversations/{uuid4()}").status_code == 404
    assert site.say(str(uuid4()), "hola").status_code == 404
    assert site.client.get("/api/conversations/not-a-uuid").status_code == 422


def test_a_chat_turn_returns_only_the_reply_state_and_done(site):
    cid = site.start()
    res = _licence_turn(site, cid)
    assert res.json() == {
        "reply": "¡Genial! ¿En qué ciudad vives?",
        "done": False,
        "state": "in_progress",
        "language": "es",
    }  # no stats, no trace, nothing about the model
    chat = site.client.get(f"/api/conversations/{cid}").json()
    assert set(chat) == {"id", "state", "done", "language", "voice", "messages"}
    assert all(set(m) == {"id", "role", "text", "at"} for m in chat["messages"])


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
    "payload",
    [
        {"text": "   ", "client_id": "abcdefgh1"},
        {"text": "x" * (MAX_MESSAGE_CHARS + 1), "client_id": "abcdefgh1"},
        {"text": "hola", "client_id": "bad id!"},
        {"text": "hola"},
        {"text": "hola", "client_id": "abcdefgh1", "extra": 1},
    ],
)
def test_bad_messages_are_refused_before_the_agent_sees_them(site, payload):
    cid = site.start()
    res = site.client.post(f"/api/conversations/{cid}/messages", json=payload)
    assert res.status_code == 422
    assert site.store.all_messages(UUID(cid))[-1].direction == "out"  # only the opening


def test_every_response_carries_a_request_id(site):
    res = site.client.get("/api/health")
    assert len(res.headers["x-request-id"]) >= 8
    mine = site.client.get("/api/health", headers={"x-request-id": "abcdef123456"})
    assert mine.headers["x-request-id"] == "abcdef123456"
    hostile = site.client.get("/api/health", headers={"x-request-id": "a b\r\nc"})
    assert hostile.headers["x-request-id"] != "a b\r\nc"


def test_a_closed_conversation_reports_done(site):
    cid = site.start()
    site.say(cid, "sí")
    site.loop.script.append(([save(Field.LICENCE, "no tengo carnet")], reply("Entiendo.", None)))
    res = site.say(cid, "no tengo carnet")
    assert res.json()["done"] is True and res.json()["state"] == "disqualified"
    again = site.say(cid, "espera")
    assert again.json()["done"] is True
    assert site.client.get(f"/api/conversations/{cid}").json()["done"] is True


# --- the behind-the-scenes record ---------------------------------------------


def _trace(site: Site, cid: str) -> dict:
    return site.client.get(f"/api/recruiter/conversations/{cid}/trace").json()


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


def test_the_trace_endpoint_joins_the_candidates_words_and_the_current_state(site):
    cid = site.start()
    _licence_turn(site, cid)
    data = _trace(site, cid)
    assert data["pending_field"] == "city" and data["conversation"]["state"] == "in_progress"
    assert [t["turn"] for t in data["turns"]] == [1, 2]
    second = data["turns"][1]
    assert second["candidate"] == "sí, tengo carnet"
    assert second["reply"] == "¡Genial! ¿En qué ciudad vives?"
    assert second["stats"]["tool_calls"][0][0] == "save_answer"
    assert second["wall_seconds"] >= 0


def test_a_fixed_line_records_why_it_replaced_the_model(site):
    cid = site.start()
    site.say(cid, "sí")
    site.loop.script.append(([], reply("¡Te garantizo el trabajo!", "licence")))
    site.say(cid, "hola")
    last = _trace(site, cid)["turns"][-1]
    assert last["stats"]["reply_source"].startswith("canonical:gate")
    assert "garantizo" not in last["reply"]  # the promise never went out


def test_the_trace_json_is_plain_data(site):
    cid = site.start()
    _licence_turn(site, cid)
    json.dumps(site.store.traces(UUID(cid))[1]["trace"])


# --- recruiter endpoints --------------------------------------------------------


def test_recruiter_list_filters_by_state_and_rejects_unknown_states(site):
    a, b = site.start(), site.start()
    site.say(b, "sí")
    site.loop.script.append(([save(Field.LICENCE, "no tengo carnet")], reply("Entiendo.", None)))
    site.say(b, "no tengo carnet")
    everything = site.client.get("/api/recruiter/conversations").json()
    assert {i["id"] for i in everything["items"]} == {a, b}
    assert everything["counts"] == {"in_progress": 1, "disqualified": 1}
    only = site.client.get("/api/recruiter/conversations?state=disqualified").json()
    assert [i["id"] for i in only["items"]] == [b]
    assert only["items"][0]["reason"] == "no_licence"
    assert site.client.get("/api/recruiter/conversations?state=banana").status_code == 400


def test_recruiter_detail_has_summary_transcript_and_timeline(site):
    cid = site.start()
    _licence_turn(site, cid)
    data = site.client.get(f"/api/recruiter/conversations/{cid}").json()
    assert data["summary"]["fields"]["Driver's licence"] == "Yes"
    assert "City was not collected" in data["summary"]["open_points"]
    # the structured output: typed values with their status and the applicant's words
    assert data["data"]["licence"] == {"value": True, "status": "valid", "said": "sí, tengo carnet"}
    assert [m["role"] for m in data["messages"]][-2:] == ["candidate", "agent"]
    texts = [e["text"] for e in data["timeline"]]
    assert any("new → in_progress" in t for t in texts) and any("licence" in t for t in texts)
    assert site.client.get(f"/api/recruiter/conversations/{uuid4()}").status_code == 404


def test_candidate_words_come_back_as_data_not_markup(site):
    # The API returns text as JSON strings; the frontend renders them as text. This pins that
    # the API never rewrites or wraps them in markup of its own.
    cid = site.start()
    attack = "<script>alert(1)</script>"
    site.say(cid, "sí")
    site.loop.script.append(([], reply("¿Tienes carnet?", "licence")))
    site.say(cid, attack)
    chat = site.client.get(f"/api/conversations/{cid}").json()
    assert chat["messages"][-2]["text"] == attack
    assert _trace(site, cid)["turns"][-1]["candidate"] == attack


def test_a_declined_conversation_still_loads_with_the_candidates_text_blank(site):
    cid = site.start()
    res = site.say(cid, "no, gracias")
    assert res.json()["done"] is True and res.json()["state"] == "abandoned"
    chat = site.client.get(f"/api/conversations/{cid}").json()
    assert [(m["role"], m["text"]) for m in chat["messages"] if m["role"] == "candidate"] == [
        ("candidate", "")
    ]
    assert (
        chat["messages"][-1]["role"] == "agent" and chat["messages"][-1]["text"]
    )  # our line stays
    detail = site.client.get(f"/api/recruiter/conversations/{cid}").json()
    assert detail["conversation"]["state"] == "abandoned"
    assert _trace(site, cid)["turns"][0]["candidate"] == ""  # the trace copes with a blank body


def test_a_nul_character_through_the_api_does_not_crash_the_turn(site):
    cid = site.start()
    site.say(cid, "sí")
    site.loop.script.append(([], reply("¿Tienes carnet?", "licence")))
    res = site.say(cid, "hola\u0000mundo")
    assert res.status_code == 200 and res.json()["reply"]


def test_an_english_chat_opens_in_english_and_reports_its_language(site):
    res = site.client.post("/api/conversations", json={"market": "mx", "language": "en"})
    data = res.json()
    assert data["language"] == "en" and "automated assistant" in data["messages"][0]["text"]
    reply_ = site.say(data["id"], "yes please")
    assert reply_.json()["language"] == "en" and "driver's license" in reply_.json()["reply"]
    assert site.client.post("/api/conversations", json={"language": "fr"}).status_code == 422


# --- erasure -----------------------------------------------------------------------------------


def _candidate_of(site, cid: str) -> UUID:
    return UUID(site.client.get(f"/api/recruiter/conversations/{cid}").json()["candidate_id"])


def test_erasing_a_candidate_removes_their_chat_and_pages_and_leaves_one_audit_event(site):
    cid = site.start()
    candidate_id = _candidate_of(site, cid)
    res = site.client.delete(f"/api/recruiter/candidates/{candidate_id}")
    assert res.status_code == 200 and res.json()["erased"] is True
    assert res.json()["removed"]["conversations"] == 1
    assert site.client.get(f"/api/conversations/{cid}").status_code == 404
    assert site.client.get(f"/api/recruiter/conversations/{cid}").status_code == 404
    assert site.client.get("/api/recruiter/conversations").json()["items"] == []
    (event,) = site.store.audit_events(candidate_id)
    assert (event["action"], event["actor"]) == ("erased", "recruiter")


def test_erasing_an_unknown_or_already_erased_candidate_is_a_404_and_adds_no_event(site):
    cid = site.start()
    candidate_id = _candidate_of(site, cid)
    assert site.client.delete(f"/api/recruiter/candidates/{uuid4()}").status_code == 404
    assert site.client.delete(f"/api/recruiter/candidates/{candidate_id}").status_code == 200
    assert site.client.delete(f"/api/recruiter/candidates/{candidate_id}").status_code == 404
    assert len(site.store.audit_events(candidate_id)) == 1


def test_a_message_to_an_erased_chat_is_a_404_not_a_server_error(site):
    cid = site.start()
    site.client.delete(f"/api/recruiter/candidates/{_candidate_of(site, cid)}")
    assert site.say(cid, "hola").status_code == 404


def test_a_chat_erased_while_its_message_is_being_handled_is_a_404_too(site, monkeypatch):
    from sazon_screening.web import app as web_app

    cid = site.start()
    candidate_id = _candidate_of(site, cid)
    real = web_app.handle_turn

    def erased_mid_turn(deps, conversation_id, text, external_id, channel="console"):
        site.store.erase_candidate(candidate_id, actor="recruiter", reason="request")
        return real(deps, conversation_id, text, external_id, channel=channel)

    monkeypatch.setattr(web_app, "handle_turn", erased_mid_turn)
    assert site.say(cid, "hola").status_code == 404
    assert len(site.store.audit_events(candidate_id)) == 1  # and nothing was left half-written


def test_the_recruiter_detail_names_the_candidate_so_a_page_can_erase_them(site):
    cid = site.start()
    assert UUID(site.client.get(f"/api/recruiter/conversations/{cid}").json()["candidate_id"])


def test_every_row_in_the_list_names_its_candidate_so_it_can_be_erased_from_there(site):
    cid = site.start()
    (row,) = site.client.get("/api/recruiter/conversations").json()["items"]
    assert row["id"] == cid
    detail = site.client.get(f"/api/recruiter/conversations/{cid}").json()
    assert row["candidate_id"] == detail["candidate_id"]
    assert site.client.delete(f"/api/recruiter/candidates/{row['candidate_id']}").status_code == 200
    assert site.client.get("/api/recruiter/conversations").json()["items"] == []


# --- recruiter actions --------------------------------------------------------------------


def _disqualified(site: Site) -> str:
    cid = site.start()
    site.say(cid, "sí")
    site.loop.script.append(([save(Field.LICENCE, "no tengo carnet")], reply("Entiendo.", None)))
    site.say(cid, "no tengo carnet")
    return cid


def _act(site: Site, cid: str, what: str, request_id: str | None = None, **body):
    return site.client.post(
        f"/api/recruiter/conversations/{cid}/{what}",
        json={
            "request_id": request_id or uuid4().hex,
            **({"reason": "checked by phone"} if what == "override" else {}),
            **body,
        },
    )


def test_advancing_a_disqualified_candidate_shows_in_list_detail_and_timeline(site):
    cid = _disqualified(site)
    res = _act(site, cid, "advance")
    assert res.status_code == 200 and res.json()["disposition"] == "advanced"
    (row,) = site.client.get("/api/recruiter/conversations").json()["items"]
    assert (row["state"], row["disposition"]) == ("disqualified", "advanced")
    detail = site.client.get(f"/api/recruiter/conversations/{cid}").json()
    assert detail["conversation"]["disposition"] == "advanced"
    assert any(e["kind"] == "action" and "advanced" in e["text"] for e in detail["timeline"])


def test_the_applicant_never_sees_the_decision(site):
    cid = _disqualified(site)
    before = site.client.get(f"/api/conversations/{cid}").json()
    _act(site, cid, "reject")
    after = site.client.get(f"/api/conversations/{cid}").json()
    assert after == before and "disposition" not in json.dumps(after)


def test_replaying_a_click_returns_the_same_result_and_one_audit_row(site):
    cid = _disqualified(site)
    first = _act(site, cid, "reject", "click-0001-abcd").json()
    again = _act(site, cid, "reject", "click-0001-abcd").json()
    assert (first["replayed"], again["replayed"]) == (False, True)
    assert again["disposition"] == "rejected"
    candidate = site.client.get(f"/api/recruiter/conversations/{cid}").json()["candidate_id"]
    assert len(site.store.audit_events(UUID(candidate))) == 1


def test_actions_on_the_wrong_conversation_or_with_a_bad_request_id_are_refused(site):
    live = site.start()
    assert _act(site, live, "advance").status_code == 409  # still going
    done = _disqualified(site)
    assert _act(site, done, "advance", "short").status_code == 422
    assert _act(site, str(uuid4()), "advance").status_code == 404
    assert _act(site, done, "advance").status_code == 200
    assert _act(site, done, "advance").status_code == 409  # already advanced, new request
    assert (
        site.client.post(f"/api/recruiter/conversations/{done}/advance", json={}).status_code == 422
    )


def test_an_override_goes_through_the_validators_and_a_bad_value_writes_nothing(site):
    cid = _disqualified(site)
    candidate = UUID(site.client.get(f"/api/recruiter/conversations/{cid}").json()["candidate_id"])
    bad = _act(site, cid, "override", field="experience_years", value="muchísimos")
    assert bad.status_code == 422
    assert _act(site, cid, "override", field="nombre", value="x").status_code == 422
    assert site.store.audit_events(candidate) == []
    good = _act(site, cid, "override", field="experience_years", value="3")
    assert good.status_code == 200
    detail = site.client.get(f"/api/recruiter/conversations/{cid}").json()
    assert detail["summary"]["fields"]["Delivery experience (years)"] == "3 (edited by recruiter)"
    assert detail["conversation"]["state"] == "disqualified"  # the rules are not run again
    (event,) = site.store.audit_events(candidate)
    assert event["detail"] == {"field": "experience_years"}


def test_a_recruiter_can_correct_the_licence_to_no(site):
    cid = _disqualified(site)
    assert _act(site, cid, "override", field="licence", value="no").status_code == 200
    detail = site.client.get(f"/api/recruiter/conversations/{cid}").json()
    assert detail["summary"]["fields"]["Driver's licence"] == "No (edited by recruiter)"


def test_acting_on_an_erased_conversation_is_not_found(site):
    cid = _disqualified(site)
    candidate = site.client.get(f"/api/recruiter/conversations/{cid}").json()["candidate_id"]
    site.client.delete(f"/api/recruiter/candidates/{candidate}")
    assert _act(site, cid, "advance").status_code == 404


def test_a_corrected_experience_flags_a_platform_that_was_skipped_and_the_recruiter_can_set_it(
    site,
):
    cid = _disqualified(site)
    site.store.apply_action(
        UUID(cid),
        request_id="seed-0001-abcd",
        action="override",
        actor="t",
        reason="seed",
        field=Field.EXPERIENCE_YEARS,
        value=FieldValue(value=0, status=FieldStatus.VALID, raw="0"),
    )
    site.store.apply_action(
        UUID(cid),
        request_id="seed-0002-abcd",
        action="override",
        actor="t",
        reason="seed",
        field=Field.EXPERIENCE_PLATFORM,
        value=FieldValue(value=None, status=FieldStatus.VALID, raw=""),
    )

    def points():
        detail = site.client.get(f"/api/recruiter/conversations/{cid}").json()
        return [p for p in detail["summary"]["open_points"] if p.startswith("Platform was")]

    assert points() == []
    assert _act(site, cid, "override", field="experience_years", value="2").status_code == 200
    assert len(points()) == 1
    assert (
        _act(site, cid, "override", field="experience_platform", value="Rappi").status_code == 200
    )
    assert points() == []
    # "none" is an answer for the platform: it is accepted, and it settles the question too
    assert (
        _act(site, cid, "override", field="experience_platform", value="ninguna").status_code == 200
    )
    assert points() == []
    assert (
        _act(site, cid, "override", field="city", value="").status_code == 422
    )  # not for the rest


def test_an_override_without_a_reason_is_refused_and_writes_nothing(site):
    cid = _disqualified(site)
    candidate = UUID(site.client.get(f"/api/recruiter/conversations/{cid}").json()["candidate_id"])
    for reason in ("", "   ", "x" * (MAX_REASON_CHARS + 1)):
        res = _act(site, cid, "override", field="experience_years", value="3", reason=reason)
        assert res.status_code == 422
    no_field = site.client.post(
        f"/api/recruiter/conversations/{cid}/override",
        json={"request_id": uuid4().hex, "field": "experience_years", "value": "3"},
    )
    assert no_field.status_code == 422
    assert site.store.audit_events(candidate) == []


def test_an_edited_answer_says_so_in_the_summary_and_the_timeline_gives_the_reason(site):
    cid = _disqualified(site)
    _act(site, cid, "override", field="experience_years", value="3", reason="he confirmed by phone")
    detail = site.client.get(f"/api/recruiter/conversations/{cid}").json()
    assert detail["summary"]["fields"]["Delivery experience (years)"] == "3 (edited by recruiter)"
    untouched = {k: v for k, v in detail["summary"]["fields"].items() if "years" not in k}
    assert untouched and all("edited" not in v for v in untouched.values())
    texts = [e["text"] for e in detail["timeline"] if e["kind"] == "field"]
    assert any("because: he confirmed by phone" in t for t in texts)


# --- analytics ------------------------------------------------------------------------------


def test_the_analytics_endpoint_returns_counts_with_the_rates(site):
    _disqualified(site)
    site.start()  # still going
    a = site.client.get("/api/recruiter/analytics").json()
    assert (a["started"], a["completed"], a["completion_rate"]) == (2, 1, 0.5)
    assert a["disqualified"] == [{"reason": "no_licence", "count": 1}]
    assert (a["from"], a["to"]) == (None, None)


def test_the_analytics_range_is_validated_and_half_open(site):
    _disqualified(site)
    assert site.client.get("/api/recruiter/analytics?from=2999-01-01").json()["started"] == 0
    assert site.client.get("/api/recruiter/analytics?to=2000-01-01").json()["started"] == 0
    assert site.client.get("/api/recruiter/analytics?from=not-a-date").status_code == 422
    same = site.client.get("/api/recruiter/analytics?from=2026-11-05&to=2026-11-05")
    assert same.status_code == 422
    backwards = site.client.get("/api/recruiter/analytics?from=2026-11-06&to=2026-11-05")
    assert backwards.status_code == 422
