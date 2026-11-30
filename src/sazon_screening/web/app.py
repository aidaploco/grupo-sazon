"""The JSON API behind the web frontend: candidate chat, recruiter list and detail, and the
behind-the-scenes trace. The pages themselves are in `frontend/` (Next.js).

Handlers are plain `def`, not `async def`: a turn blocks for up to the loop deadline, and
FastAPI runs plain handlers in a threadpool, so one slow turn never freezes the others.

There is no login. The recruiter endpoints return candidates' own words, so the server binds
to localhost by default (see `__main__.py`) and the README names this as a known limit.
"""

import re
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from sazon_screening.adapters.store_pg import ActionRefused, PgStore
from sazon_screening.core.models import (
    ConversationRecord,
    Field,
    FieldStatus,
    FieldValue,
    MessageRecord,
)
from sazon_screening.core.outcomes import Outcome
from sazon_screening.core.states import TERMINAL, State
from sazon_screening.core.summary import build_summary
from sazon_screening.core.turn import MAX_INPUT_CHARS, Deps, begin, handle_turn
from sazon_screening.core.validation import validate
from sazon_screening.settings import Settings
from sazon_screening.voice.token import (
    call_in_progress,
    mint_call_token,
    voice_configured,
)

CHANNEL = "web"
MAX_MESSAGE_CHARS = MAX_INPUT_CHARS  # refused here first; the core caps it too
MAX_REASON_CHARS = 500
_CLIENT_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_STATES = [s.value for s in State]


class Incoming(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    client_id: str  # fresh per send from the browser; a retry of the same send reuses it


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str  # one per click; a retry of the same click reuses it


class Override(Decision):
    field: Field
    value: str = ""  # what the recruiter typed; checked by the same validators as the chat
    reason: str = ""  # why: kept with the answer's history, so an erasure removes it too


# Why a recruiter action was refused, and the status it gets. All of them are "that is not allowed
# now", so 409; a value that fails validation is 422 and never reaches the store.
_REFUSALS = {
    "not_finished": "the conversation is still going: wait for it to finish",
    "no_consent": "the candidate never gave consent, so there is nothing to act on",
    "already": "that decision is already recorded",
    "request_reused": "that request id was already used for something else",
}
# A recruiter may set a "no" licence: it is a fact they are correcting, not an answer to act on.
_OVERRIDABLE = {Outcome.OK, Outcome.DATE_FAR_OUT, Outcome.LICENCE_NO}


class NewConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    market: Literal["es", "mx"] = "es"
    language: Literal["es", "en"] = "es"  # the opening's language, from the link


def _message(m: MessageRecord) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "role": "candidate" if m.direction == "in" else "agent",
        "text": m.body,
        "at": m.created_at,
    }


def _headline(record: ConversationRecord, *, voice: bool) -> dict[str, Any]:
    fields = {f.value: v for f, v in record.fields.items()}
    return {
        "id": str(record.id),
        "candidate_id": str(record.candidate_id),
        "disposition": record.disposition,
        "state": record.state.value,
        "reason": record.outcome_reason.value if record.outcome_reason else None,
        "flagged": record.flagged,
        "market": record.market,
        "channel": record.channel,
        "voice": voice,  # anything was said on a call; otherwise it was typed
        "language": record.language,
        "name": fields["name"].raw if "name" in fields else None,
        "city": fields["city"].value if "city" in fields else None,
        "started_at": record.started_at,
        "ended_at": record.ended_at,
    }


def _audit_text(event: dict[str, Any]) -> str:
    detail = event["detail"]
    if event["action"] == "override":
        return f"{event['actor']} overrode {detail.get('field')}"
    before = detail.get("from") or "no decision"
    return f"{event['actor']} marked {detail.get('to')} (was {before})"


def create_app(
    deps: Deps,
    store: PgStore,
    settings: Settings | None = None,
    call_open: Callable[[Settings, UUID], bool] = call_in_progress,
) -> FastAPI:
    app = FastAPI(title="Grupo Sazón screening API", docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def correlation_id(request: Request, call_next: Any) -> Response:
        rid = request.headers.get("x-request-id", "")
        rid = rid if _CLIENT_ID.match(rid) else uuid.uuid4().hex[:12]
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        return response

    def conversation_or_404(conversation_id: UUID) -> ConversationRecord:
        try:
            return store.get_conversation(conversation_id)
        except KeyError:
            raise HTTPException(404, "conversation not found") from None

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # --- candidate chat -------------------------------------------------------

    @app.post("/api/conversations", status_code=201)
    def start(body: NewConversation) -> dict[str, Any]:
        record = store.create_conversation(
            channel=CHANNEL, market=body.market, language=body.language
        )
        begin(deps, record.id)
        return chat_state(record.id)

    def chat_state(conversation_id: UUID) -> dict[str, Any]:
        record = conversation_or_404(conversation_id)
        return {
            "id": str(record.id),
            "state": record.state.value,
            "done": record.state in TERMINAL,
            "language": record.language,
            # Whether the page may offer a call: only where the keys are set.
            "voice": settings is not None and voice_configured(settings),
            "messages": [_message(m) for m in store.all_messages(conversation_id)],
        }

    @app.get("/api/conversations/{conversation_id}")
    def chat(conversation_id: UUID) -> dict[str, Any]:
        return chat_state(conversation_id)

    @app.post("/api/conversations/{conversation_id}/voice")
    def voice(conversation_id: UUID) -> dict[str, str]:
        """A token to join a call about this conversation. The worker is dispatched on joining."""
        record = conversation_or_404(conversation_id)
        if record.state in TERMINAL:
            raise HTTPException(409, "the conversation has finished")
        if settings is None or not voice_configured(settings):
            raise HTTPException(503, "voice is not set up on this server")
        if call_open(settings, conversation_id):
            raise HTTPException(409, "a call is already open for this conversation")
        if not store.start_voice_call(conversation_id, settings.voice_daily_cap):
            raise HTTPException(429, "the daily limit of calls has been reached")
        call = mint_call_token(settings, conversation_id)
        return {"url": call.url, "room": call.room, "token": call.token}

    @app.post("/api/conversations/{conversation_id}/messages")
    def send_message(conversation_id: UUID, body: Incoming) -> Response:
        record = conversation_or_404(conversation_id)
        text = body.text.strip()
        if not text:
            raise HTTPException(422, "empty message")
        if len(text) > MAX_MESSAGE_CHARS:
            raise HTTPException(422, f"message longer than {MAX_MESSAGE_CHARS} characters")
        if not _CLIENT_ID.match(body.client_id):
            raise HTTPException(422, "bad client_id")
        # The dedupe index spans all conversations, so the id carries the conversation.
        external_id = f"{conversation_id}:{body.client_id}"
        try:
            result = handle_turn(deps, record.id, text, external_id, channel=CHANNEL)
            language = store.get_conversation(record.id).language
        except (KeyError, psycopg.errors.ForeignKeyViolation):
            # Erased while this message was being handled: the conversation is gone, not broken.
            raise HTTPException(404, "conversation not found") from None
        # Only the reply, whether the chat is over and its language go to the browser (the page's
        # own text follows the language): never the trace.
        return JSONResponse(
            {
                "reply": result.reply,
                "done": result.state in TERMINAL,
                "state": result.state.value,
                "language": language,
            }
        )

    # --- recruiter endpoints --------------------------------------------------

    @app.get("/api/recruiter/conversations")
    def recruiter_list(state: str | None = None) -> dict[str, Any]:
        if state is not None and state not in _STATES:
            raise HTTPException(400, "unknown state")
        records = store.list_conversations(state)
        spoken = store.spoken([r.id for r in records])
        return {
            "counts": store.state_counts(),
            "items": [_headline(r, voice=r.id in spoken) for r in records],
        }

    @app.get("/api/recruiter/analytics")
    def recruiter_analytics(
        start: Annotated[date | None, Query(alias="from")] = None,
        end: Annotated[date | None, Query(alias="to")] = None,
    ) -> dict[str, Any]:
        """Numbers for the strip over the conversations that started from `from` (included) up to
        `to` (not included), both optional. Counts come with the rates, so "3 of 5" is visible."""
        if start is not None and end is not None and start >= end:
            raise HTTPException(422, "`from` must be before `to`")

        def midnight(day: date | None) -> datetime | None:
            return datetime(day.year, day.month, day.day, tzinfo=UTC) if day else None

        return {
            "from": start.isoformat() if start else None,
            "to": end.isoformat() if end else None,
            **store.analytics(midnight(start), midnight(end)),
        }

    @app.get("/api/recruiter/conversations/{conversation_id}")
    def recruiter_detail(conversation_id: UUID) -> dict[str, Any]:
        record = conversation_or_404(conversation_id)
        summary = build_summary(record)
        timeline = [
            {
                "at": t["at"],
                "kind": "state",
                "text": f"{t['from_state']} → {t['to_state']} ({t['trigger']})",
            }
            for t in store.transitions(conversation_id)
        ] + [
            {
                "at": h["at"],
                "kind": "field",
                "text": (
                    f"{h['field']} = {h['value']!r} [{h['status']}, {h['source']}, {h['outcome']}]"
                    + (f" because: {h['reason']}" if h["reason"] else "")
                ),
            }
            for h in store.field_history(conversation_id)
        ]
        timeline += [
            {"at": a["at"], "kind": "action", "text": _audit_text(a)}
            for a in store.conversation_audit(conversation_id)
        ]
        timeline.sort(key=lambda e: e["at"])
        return {
            "candidate_id": str(record.candidate_id),
            "conversation": _headline(record, voice=bool(store.spoken([record.id]))),
            "summary": {
                "state": summary.state.value,
                "reason": summary.reason,
                "fields": summary.fields,
                "open_points": summary.open_points,
                "flagged": summary.flagged,
            },
            # The structured output of the extraction: every screening field as typed JSON, with
            # its validation status and the applicant's own words. `summary.fields` is the same
            # data written for a person to read.
            "data": {
                f.value: {"value": v.value, "status": v.status.value, "said": v.raw}
                for f, v in record.fields.items()
            },
            "messages": [_message(m) for m in store.all_messages(conversation_id)],
            "timeline": timeline,
        }

    def act(conversation_id: UUID, body: Decision, action: str, **extra: Any) -> dict[str, Any]:
        conversation_or_404(conversation_id)
        if not _CLIENT_ID.match(body.request_id):
            raise HTTPException(422, "bad request_id")
        try:
            done = store.apply_action(
                conversation_id,
                request_id=body.request_id,
                action=action,
                actor="recruiter",  # no login: the actor is the role, not a person
                **extra,
            )
        except KeyError:
            raise HTTPException(404, "conversation not found") from None  # erased meanwhile
        except ActionRefused as refused:
            raise HTTPException(409, _REFUSALS[refused.code]) from None
        return {"ok": True, **done}

    @app.post("/api/recruiter/conversations/{conversation_id}/advance")
    def advance(conversation_id: UUID, body: Decision) -> dict[str, Any]:
        """Move a finished candidate forward. Their state stays as the agent left it."""
        return act(conversation_id, body, "advance")

    @app.post("/api/recruiter/conversations/{conversation_id}/reject")
    def reject(conversation_id: UUID, body: Decision) -> dict[str, Any]:
        return act(conversation_id, body, "reject")

    @app.post("/api/recruiter/conversations/{conversation_id}/override")
    def override(conversation_id: UUID, body: Override) -> dict[str, Any]:
        """Correct one answer on a finished conversation. The new value goes through the same
        validators as an answer in the chat; the outcome rules are not run again (state stays)."""
        conversation_or_404(conversation_id)
        result = validate(body.field, body.value.strip(), today=deps.clock.now().date())
        # "No platform" is a real answer for the platform field (a null value), and only there.
        nothing = result.value is None and body.field is not Field.EXPERIENCE_PLATFORM
        if result.outcome not in _OVERRIDABLE or nothing:
            raise HTTPException(422, "that value is not valid for this field")
        reason = body.reason.strip()
        if not reason or len(reason) > MAX_REASON_CHARS:
            raise HTTPException(422, f"a reason of 1 to {MAX_REASON_CHARS} characters is required")
        item = FieldValue(
            value=result.value,
            status=FieldStatus.VALID,
            raw=body.value.strip(),
            note=result.note,
            edited_by="recruiter",
        )
        return act(conversation_id, body, "override", field=body.field, value=item, reason=reason)

    @app.delete("/api/recruiter/candidates/{candidate_id}")
    def erase_candidate(candidate_id: UUID) -> dict[str, Any]:
        """Remove everything held about a candidate, every conversation included, and leave one
        audit event. With no login the actor is simply "recruiter"."""
        removed = store.erase_candidate(candidate_id, actor="recruiter", reason="request")
        if removed is None:
            raise HTTPException(404, "candidate not found")
        return {"erased": True, "removed": removed}

    @app.get("/api/recruiter/conversations/{conversation_id}/trace")
    def recruiter_trace(conversation_id: UUID) -> dict[str, Any]:
        record = conversation_or_404(conversation_id)
        by_id = {m.id: m for m in store.all_messages(conversation_id)}
        turns = []
        for row in store.traces(conversation_id):
            message = by_id.get(row["message_id"])
            turns.append(
                {
                    "turn": row["turn"],
                    "at": row["created_at"],
                    "candidate": message.body if message else None,
                    **row["trace"],
                }
            )
        return {
            "conversation": _headline(record, voice=bool(store.spoken([record.id]))),
            "pending_field": record.pending_field,
            "pending_outcome": record.pending_outcome,
            "turns": turns,
        }

    return app
