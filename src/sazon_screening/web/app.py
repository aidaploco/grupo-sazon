"""The web app: candidate chat, and the recruiter's list, detail and behind-the-scenes views.

Handlers are plain `def`, not `async def`: a turn blocks for up to the loop deadline, and
FastAPI runs plain handlers in a threadpool, so one slow turn never freezes the others.

There is no login. The recruiter pages show candidates' own words, so the server binds to
localhost by default (see `__main__.py`) and the README names this as a known limit.
"""

import re
import uuid
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict

from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.models import Field, FieldStatus
from sazon_screening.core.states import TERMINAL, State
from sazon_screening.core.summary import build_summary
from sazon_screening.core.turn import Deps, begin, handle_turn

HERE = Path(__file__).parent
CHANNEL = "web"
MAX_MESSAGE_CHARS = 2000  # a length cap in code; the model-based guardrail is M4
_CLIENT_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
_STATES = [s.value for s in State]


class Incoming(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    client_id: str  # fresh per send from the browser; a retry of the same send reuses it


def create_app(deps: Deps, store: PgStore) -> FastAPI:
    app = FastAPI(title="Grupo Sazón screening", docs_url=None, redoc_url=None)
    templates = Jinja2Templates(directory=HERE / "templates")  # autoescape is on for .html
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.middleware("http")
    async def correlation_id(request: Request, call_next: Any) -> Response:
        rid = request.headers.get("x-request-id", "")
        rid = rid if _CLIENT_ID.match(rid) else uuid.uuid4().hex[:12]
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        return response

    def conversation_or_404(conversation_id: UUID):
        try:
            return store.get_conversation(conversation_id)
        except KeyError:
            raise HTTPException(404, "conversation not found") from None

    # --- candidate chat -------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def start_page(request: Request) -> Response:
        return templates.TemplateResponse(request, "start.html", {})

    @app.post("/start")
    def start(market: str = "es") -> Response:
        if market not in ("es", "mx"):
            raise HTTPException(400, "unknown market")
        record = store.create_conversation(channel=CHANNEL, market=market)  # type: ignore[arg-type]
        begin(deps, record.id)
        return RedirectResponse(f"/c/{record.id}", status_code=303)

    @app.get("/c/{conversation_id}", response_class=HTMLResponse)
    def chat_page(request: Request, conversation_id: UUID) -> Response:
        record = conversation_or_404(conversation_id)
        messages = store.all_messages(conversation_id)
        return templates.TemplateResponse(
            request,
            "chat.html",
            {"record": record, "messages": messages, "done": record.state in TERMINAL},
        )

    @app.post("/c/{conversation_id}/message")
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
        result = handle_turn(deps, record.id, text, external_id, channel=CHANNEL)
        # Only the reply and whether the chat is over go to the browser: never the trace.
        return JSONResponse(
            {"reply": result.reply, "done": result.state in TERMINAL, "state": result.state.value}
        )

    # --- recruiter views ------------------------------------------------------

    @app.get("/recruiter", response_class=HTMLResponse)
    def recruiter_list(request: Request, state: str | None = None) -> Response:
        if state is not None and state not in _STATES:
            raise HTTPException(400, "unknown state")
        rows = []
        for record in store.list_conversations(state):
            fields = {f.value: v for f, v in record.fields.items()}
            rows.append(
                {
                    "record": record,
                    "name": fields["name"].raw if "name" in fields else None,
                    "city": fields["city"].value if "city" in fields else None,
                }
            )
        return templates.TemplateResponse(
            request,
            "recruiter_list.html",
            {"rows": rows, "states": _STATES, "current": state, "counts": store.state_counts()},
        )

    @app.get("/recruiter/{conversation_id}", response_class=HTMLResponse)
    def recruiter_detail(request: Request, conversation_id: UUID) -> Response:
        record = conversation_or_404(conversation_id)
        history = store.field_history(conversation_id)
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
            for h in history
        ]
        timeline.sort(key=lambda e: e["at"])
        return templates.TemplateResponse(
            request,
            "recruiter_detail.html",
            {
                "record": record,
                "summary": build_summary(record),
                "messages": store.all_messages(conversation_id),
                "timeline": timeline,
                "unvalidated": [
                    f.value
                    for f, v in record.fields.items()
                    if v.status is FieldStatus.NEEDS_REVIEW
                ],
                "field_names": [f.value for f in Field],
            },
        )

    def trace_context(conversation_id: UUID) -> dict[str, Any]:
        record = conversation_or_404(conversation_id)
        by_id = {m.id: m for m in store.all_messages(conversation_id)}
        turns = []
        for row in store.traces(conversation_id):
            message = by_id.get(row["message_id"])
            turns.append(
                {
                    "turn": row["turn"],
                    "candidate": message.body if message else None,
                    "at": row["created_at"],
                    "t": row["trace"],
                }
            )
        return {"record": record, "turns": turns}

    @app.get("/recruiter/{conversation_id}/trace", response_class=HTMLResponse)
    def trace_page(request: Request, conversation_id: UUID, fragment: bool = False) -> Response:
        template = "trace_turns.html" if fragment else "trace.html"
        return templates.TemplateResponse(request, template, trace_context(conversation_id))

    return app
