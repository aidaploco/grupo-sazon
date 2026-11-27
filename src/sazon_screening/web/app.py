"""The JSON API behind the web frontend: candidate chat, recruiter list and detail, and the
behind-the-scenes trace. The pages themselves are in `frontend/` (Next.js).

Handlers are plain `def`, not `async def`: a turn blocks for up to the loop deadline, and
FastAPI runs plain handlers in a threadpool, so one slow turn never freezes the others.

There is no login. The recruiter endpoints return candidates' own words, so the server binds
to localhost by default (see `__main__.py`) and the README names this as a known limit.
"""

import re
import uuid
from typing import Any, Literal
from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.models import ConversationRecord, MessageRecord
from sazon_screening.core.states import TERMINAL, State
from sazon_screening.core.summary import build_summary
from sazon_screening.core.turn import MAX_INPUT_CHARS, Deps, begin, handle_turn

CHANNEL = "web"
MAX_MESSAGE_CHARS = MAX_INPUT_CHARS  # refused here first; the core caps it too
_CLIENT_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_STATES = [s.value for s in State]


class Incoming(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    client_id: str  # fresh per send from the browser; a retry of the same send reuses it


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


def _headline(record: ConversationRecord) -> dict[str, Any]:
    fields = {f.value: v for f, v in record.fields.items()}
    return {
        "id": str(record.id),
        "candidate_id": str(record.candidate_id),
        "state": record.state.value,
        "reason": record.outcome_reason.value if record.outcome_reason else None,
        "flagged": record.flagged,
        "market": record.market,
        "channel": record.channel,
        "language": record.language,
        "name": fields["name"].raw if "name" in fields else None,
        "city": fields["city"].value if "city" in fields else None,
        "started_at": record.started_at,
        "ended_at": record.ended_at,
    }


def create_app(deps: Deps, store: PgStore) -> FastAPI:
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
            "messages": [_message(m) for m in store.all_messages(conversation_id)],
        }

    @app.get("/api/conversations/{conversation_id}")
    def chat(conversation_id: UUID) -> dict[str, Any]:
        return chat_state(conversation_id)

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
        return {
            "counts": store.state_counts(),
            "items": [_headline(r) for r in store.list_conversations(state)],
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
                ),
            }
            for h in store.field_history(conversation_id)
        ]
        timeline.sort(key=lambda e: e["at"])
        return {
            "candidate_id": str(record.candidate_id),
            "conversation": _headline(record),
            "summary": {
                "state": summary.state.value,
                "reason": summary.reason,
                "fields": summary.fields,
                "open_points": summary.open_points,
                "flagged": summary.flagged,
            },
            "messages": [_message(m) for m in store.all_messages(conversation_id)],
            "timeline": timeline,
        }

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
            "conversation": _headline(record),
            "pending_field": record.pending_field,
            "pending_outcome": record.pending_outcome,
            "turns": turns,
        }

    return app
