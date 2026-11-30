"""One conversation turn. The model reads; this code decides.

`handle_turn` is Phase 2 §4 as code: dedupe, load, consent, extract, validate, decide,
compose, persist (one transaction), return the reply. The model's only job is step
"extract". Which field comes next, every disqualification, and every word the
candidate reads are decided here and in `lines.py`.

Input guardrails (M4) and the sweeper (M5) are not here yet; Spanish and English are.
"""

import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import JsonValue

from sazon_screening.core.areas import LOOKUP
from sazon_screening.core.confirm import judge, quick
from sazon_screening.core.language import detect_language, resolve_language
from sazon_screening.core.lines import (
    ASK_LINE,
    confirm_summary,
    line,
    readback,
    readback_changed,
)
from sazon_screening.core.models import (
    FIELD_ORDER,
    READBACK,
    CandidateContext,
    ConversationRecord,
    Field,
    FieldStatus,
    FieldValue,
    FieldWrite,
    HistoryItem,
    InboundResult,
    Lang,
    Market,
    OutboundMessage,
    ProposedField,
    TurnCommit,
    TurnUpdate,
)
from sazon_screening.core.outcomes import RULES, Next, Outcome, decide
from sazon_screening.core.ports import LLM, Clock, InputGuard, LoopOptions, Store, ToolLoop
from sazon_screening.core.states import TERMINAL, Reason, State
from sazon_screening.core.validation import Result, city_label, city_note, normalise, validate

MAX_INPUT_CHARS = (
    2000  # a longer message is not read: a person answering these questions never needs it
)
EXTRACT_ATTEMPTS = 2  # one try, one retry, then the fallback line
STALE_AFTER_SECONDS = 60  # an unprocessed duplicate older than this is processed now
_TZ = {"es": ZoneInfo("Europe/Madrid"), "mx": ZoneInfo("America/Mexico_City")}

# When the model finds no answer to the pending field, that is the same failure as an
# unreadable answer, so it takes the same outcome and the same re-ask/hand-off path.
_NO_ANSWER: dict[Field, Outcome] = {
    Field.LICENCE: Outcome.UNREADABLE_LICENCE,
    Field.CITY: Outcome.UNREADABLE_CITY,
    Field.AVAILABILITY: Outcome.AMBIGUOUS_AVAILABILITY,
    Field.SCHEDULE: Outcome.AMBIGUOUS_SCHEDULE,
    Field.EXPERIENCE_YEARS: Outcome.INVALID_EXPERIENCE,
    Field.EXPERIENCE_PLATFORM: Outcome.INVALID_EXPERIENCE,
    Field.START_DATE: Outcome.INVALID_START_DATE,
    Field.NAME: Outcome.INVALID_NAME,
}


@dataclass
class Deps:
    store: Store
    llm: LLM
    clock: Clock
    # When set, turns after consent run as the bounded tool loop (core/loop.py); otherwise as a
    # plain read of the message (used by the tests and as the safety net's reader).
    tool_llm: ToolLoop | None = None
    # Screens every message after consent for injection and abuse, beside the loop. None: off.
    guard: InputGuard | None = None
    # A call keeps its language: a stray "Hello?" in a Spanish call must not turn the replies into
    # English the Spanish voice cannot speak. Changing language is a handover, not a message.
    keep_language: bool = False
    loop_options: LoopOptions = field(default_factory=LoopOptions)


@dataclass(frozen=True)
class TurnResult:
    reply: str | None  # None: nothing to send (a duplicate of a turn still in flight)
    state: State
    duplicate: bool = False
    stats: dict[str, Any] | None = None  # how the turn ran: calls, tokens, reply source
    line_id: str | None = None  # which fixed line the reply is ("readback"), or "model_reply"


@dataclass
class _Plan:
    """What one turn decided. Mutated while applying proposals, then turned into a commit."""

    writes: list[FieldWrite] = field(default_factory=list)
    reasks: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    new_state: State | None = None
    reason: Reason | None = None
    pending_field: str | None = None
    pending_outcome: str | None = None
    consented: bool = False
    reply_id: str | None = None
    reply_vars: dict[str, str] = field(default_factory=dict)
    reply_text: str | None = None  # the model's own words, when its reply is allowed out
    ack: str | None = None  # one-round mode: a short reaction put before a fixed question
    # What the read-back and the confirmation line are made from. They are worded last, once the
    # turn's language is settled, so they cannot come out in the wrong one.
    readback_fields: dict[Field, FieldValue] | None = None
    confirm_items: list[tuple[Field, FieldValue]] | None = None
    net_language: Lang | None = None  # the safety-net read's language, a fallback
    resumed: bool = False  # this message ended a silence: the conversation was stalled until now
    erase_candidate_text: bool = False  # consent declined: blank what they wrote
    flagged: bool = False
    language: Lang | None = None  # set by the loop, from the model's read of the message
    stats: dict[str, Any] = field(default_factory=dict)


def _today(record: ConversationRecord, clock: Clock) -> date:
    return clock.now().astimezone(_TZ[record.market]).date()


# --- public entry points ---------------------------------------------------


def begin(deps: Deps, conversation_id: UUID) -> TurnResult:
    """Send the opening and move new -> in_progress."""
    record = deps.store.get_conversation(conversation_id)
    if record.state is not State.NEW:
        return TurnResult(None, record.state)
    text = line("opening", record.language, market=record.market)
    result = deps.store.commit_turn(
        TurnCommit(
            conversation_id=record.id,
            expected_state=State.NEW,
            expected_version=record.version,
            new_state=State.IN_PROGRESS,
            trigger="opening",
            language=record.language,
            reask_counts={},
            outbound=OutboundMessage(
                body=text,
                line_id="opening",
                language=record.language,
                delivery_key=f"{record.id}:opening",
            ),
        )
    )
    if not result.ok:  # someone else already opened it
        return TurnResult(None, deps.store.get_conversation(conversation_id).state)
    return TurnResult(text, State.IN_PROGRESS)


def handle_turn(
    deps: Deps,
    conversation_id: UUID,
    text: str,
    external_message_id: str,
    channel: str = "console",
) -> TurnResult:
    # Postgres text cannot hold a NUL byte, and nothing a person types needs one. Without this a
    # single stray character would raise inside the store and the candidate would get no reply.
    text = text.replace("\x00", "")
    too_long = len(text) > MAX_INPUT_CHARS
    text = text[:MAX_INPUT_CHARS]  # what is stored and shown is capped too
    # 1. Dedupe: the inbound row is committed first, so a redelivery never runs twice.
    inbound = deps.store.record_inbound(conversation_id, channel, external_message_id, text)
    if inbound.duplicate:
        if inbound.processed:
            record = deps.store.get_conversation(conversation_id)
            return TurnResult(inbound.stored_reply, record.state, duplicate=True)
        age = (deps.clock.now() - inbound.created_at).total_seconds()
        if age < STALE_AFTER_SECONDS:  # the first delivery is probably still running
            return TurnResult(None, deps.store.get_conversation(conversation_id).state, True)
        # Older than that: the first delivery crashed mid-turn. Process it now.

    # The turn is rerun once if another turn moved the conversation first, then falls back.
    for _ in range(2):
        record = deps.store.get_conversation(conversation_id)
        if record.state is State.STALLED:
            # Any reply resumes a stalled conversation. It is its own commit, before the turn
            # runs: a stalled conversation may only go back to in_progress or on to abandoned, so
            # a turn that ends it (qualified, disqualified, needs_review) could not be committed
            # from there.
            resumed = _resume(deps, record)
            if resumed is None:
                continue  # someone else moved it first: look again
            record, came_back = resumed, True
        else:
            came_back = False
        commit_and_text = _run_turn(
            deps, record, inbound, text, too_long=too_long, resumed=came_back
        )
        if commit_and_text is None:
            break
        commit, reply, stats = commit_and_text
        if deps.store.commit_turn(commit).ok:
            line_id = commit.outbound.line_id if commit.outbound else None
            return TurnResult(reply, commit.new_state or record.state, stats=stats, line_id=line_id)
    record = deps.store.get_conversation(conversation_id)
    return TurnResult(line("fallback", record.language, market=record.market), record.state)


# --- the turn --------------------------------------------------------------


def _resume(deps: Deps, record: ConversationRecord) -> ConversationRecord | None:
    """stalled -> in_progress, everything else as it was. None if the conversation moved first."""
    result = deps.store.commit_turn(
        TurnCommit(
            conversation_id=record.id,
            expected_state=State.STALLED,
            expected_version=record.version,
            new_state=State.IN_PROGRESS,
            trigger="reply",
            actor="candidate",
            pending_field=record.pending_field,
            pending_outcome=record.pending_outcome,
            language=record.language,
            reask_counts=record.reask_counts,
            notes=record.notes,
        )
    )
    return result.record if result.ok else None


def _run_turn(
    deps: Deps,
    record: ConversationRecord,
    inbound: InboundResult,
    text: str,
    *,
    too_long: bool = False,
    resumed: bool = False,
) -> tuple[TurnCommit, str, dict[str, Any]] | None:
    plan = _Plan(reasks=dict(record.reask_counts), notes=list(record.notes), resumed=resumed)
    started = time.monotonic()

    if record.state is State.NEW:
        return None  # not opened yet: the channel must call begin() first
    if record.state in TERMINAL:
        # Someone we stopped hearing from has not been passed to a recruiter: do not say they have.
        silent = record.state is State.ABANDONED and record.outcome_reason is Reason.SILENCE
        plan.reply_id = "closed_for_silence" if silent else "already_closed"
        plan.stats["mode"] = "closed"
    elif too_long:
        # Not read at all (no model call, no guard, nothing saved): a fixed line asks for less.
        plan.stats["mode"] = "too_long"
        plan.reply_id = "message_too_long"
        plan.pending_field, plan.pending_outcome = record.pending_field, record.pending_outcome
    elif record.consented_at is None:
        plan.stats["mode"] = "consent"
        _consent(deps, record, text, plan)
    elif deps.tool_llm is not None:
        from sazon_screening.core.loop import (
            run_loop_turn,  # imported here to avoid an import cycle
        )

        run_loop_turn(deps, record, inbound, text, plan)
    else:
        plan.stats["mode"] = "plain"
        reader = _Reader(deps, record, inbound, text)
        _decide(deps, record, reader, text, plan)
        if reader.update is not None:
            plan.language = reader.update.language

    # One language for every fixed line this turn: the model's own report if it wrote a reply,
    # else the safety net's read, else a code guess from the words, else what we had.
    language = resolve_language(plan.language, plan.net_language, text, record.language)
    if deps.keep_language:
        language = record.language
    if detect_language(text) is None:
        # A message with no language in it (a name, a city, "why?") says nothing about language:
        # the model's read of "Marco Diaz" or "new york" flipped an English chat to Spanish.
        language = record.language
    market = _market_after(record, plan)
    reply = _compose(plan, language, market)
    commit = TurnCommit(
        conversation_id=record.id,
        expected_state=record.state,
        expected_version=record.version,
        new_state=plan.new_state,
        trigger="turn",
        outcome_reason=plan.reason,
        consented_at=deps.clock.now() if plan.consented else None,
        pending_field=plan.pending_field,
        pending_outcome=plan.pending_outcome,
        language=language,
        market=market if market != record.market else None,
        reask_counts=plan.reasks,
        notes=plan.notes,
        flagged=plan.flagged,
        field_writes=plan.writes,
        inbound_message_id=inbound.message_id,
        outbound=OutboundMessage(
            body=reply,
            line_id=plan.reply_id,
            language=language,
            delivery_key=f"{record.id}:turn:{inbound.turn}",
        ),
        erase_candidate_text=plan.erase_candidate_text,
        trace=_trace(record, plan, reply, time.monotonic() - started),
    )
    return commit, reply, plan.stats


def _market_after(record: ConversationRecord, plan: _Plan) -> Market:
    """Where they live decides the market, whatever page they started on: a Mexican city they
    gave or confirmed in a Spain chat moves the conversation to Mexico (wording, time zone)."""
    market = record.market
    for write in plan.writes:
        value = write.value.value
        if write.field is Field.CITY and isinstance(value, str):
            area = LOOKUP.get(normalise(value))
            if area is not None and write.value.status is FieldStatus.VALID:
                market = area.market
    return market


def _compose(plan: _Plan, lang: Lang, market: Market) -> str:
    """The words that go out: the model's own, or the canonical line in the turn's language."""
    if plan.reply_text:
        return plan.reply_text
    reply_id = plan.reply_id or "fallback"
    if plan.ack and reply_id.startswith("ask_"):
        return f"{plan.ack} {line(reply_id, lang, market=market)}"
    if reply_id == "readback" and plan.readback_fields is not None:
        return readback(plan.readback_fields, lang, market)
    if reply_id == "readback_changed" and plan.readback_fields is not None:
        changed = [w for w in plan.writes if w.source == "correction"]
        latest = {w.field: w.value for w in changed}  # a field changed twice counts once
        return readback_changed(list(latest.items()), lang, market)
    variables = dict(plan.reply_vars)
    if "city" in variables and reply_id == "confirm_city":
        variables["city"] = city_label(str(variables["city"]), market, lang)
    if reply_id == "confirm_values" and plan.confirm_items is not None:
        variables["summary"] = confirm_summary(plan.confirm_items, lang, market)
    return line(reply_id, lang, market=market, **variables)


def _trace(record: ConversationRecord, plan: _Plan, reply: str, seconds: float) -> dict[str, Any]:
    """What the behind-the-scenes view shows for this turn. Holds no copy of the candidate's
    message; the view joins it from `messages`."""
    return {
        "state_before": record.state.value,
        "state_after": (plan.new_state or record.state).value,
        "pending_before": [record.pending_field, record.pending_outcome],
        "pending_after": [plan.pending_field, plan.pending_outcome],
        "reply_id": plan.reply_id,
        "reply": reply,
        "writes": [
            {
                "field": w.field.value,
                "value": w.value.value,
                "status": w.value.status.value,
                "source": w.source,
                "outcome": w.outcome,
            }
            for w in plan.writes
        ],
        "flagged": plan.flagged,
        "wall_seconds": round(seconds, 2),
        "stats": plan.stats,
    }


class _Reader:
    """Reads the candidate's message with the model, but only if a step needs it.

    A plain "sí" to a confirmation is judged without extraction, so most confirmations
    cost one small call or none. The result is kept, so a step asking twice pays once.
    """

    def __init__(
        self, deps: Deps, record: ConversationRecord, inbound: InboundResult, text: str
    ) -> None:
        self._deps, self._record, self._inbound, self._text = deps, record, inbound, text
        self.update: TurnUpdate | None = None
        self._tried = False

    def get(self) -> TurnUpdate | None:
        if self._tried:
            return self.update
        self._tried = True
        history = [
            HistoryItem(role="candidate" if m.direction == "in" else "agent", text=m.body)
            for m in self._deps.store.recent_messages(self._record.id)
            if m.id != self._inbound.message_id
        ]
        context = CandidateContext(
            language=self._record.language,
            market=self._record.market,
            pending_field=self._record.pending_field,
            fields=self._record.fields,
            history=history,
        )
        for _ in range(EXTRACT_ATTEMPTS):
            try:
                self.update = self._deps.llm.extract(context, self._text)
                return self.update
            except Exception:  # noqa: BLE001 - a vendor error, a refusal, or a schema failure
                continue
        return None


def _could_not_read(record: ConversationRecord, plan: _Plan) -> None:
    """Extraction failed twice: nothing changes, and they are asked to repeat."""
    plan.reply_id = "fallback"
    plan.pending_field = record.pending_field
    plan.pending_outcome = record.pending_outcome


def _consent(deps: Deps, record: ConversationRecord, text: str, plan: _Plan) -> None:
    """Nothing is extracted before consent. Only the yes/no judge reads the reply."""
    verdict = judge(deps.llm, text)
    asked_before = record.reask_counts.get("consent", 0)
    if verdict == "yes":
        plan.consented = True
        plan.reasks.pop("consent", None)
        _ask_next(plan, {})
    elif verdict == "no" or asked_before >= 1:
        # An answer we cannot read twice is treated as no: without a clear yes we have
        # no consent, so we stop and store nothing.
        plan.new_state = State.ABANDONED
        plan.reason = Reason.CONSENT_DECLINED
        plan.reply_id = "close_consent_declined"
        plan.erase_candidate_text = True
    else:
        plan.reasks["consent"] = asked_before + 1
        plan.reply_id = "consent_unclear"


def _decide(
    deps: Deps, record: ConversationRecord, reader: _Reader, text: str, plan: _Plan
) -> None:
    fields = dict(record.fields)
    plan.pending_field = record.pending_field
    today = _today(record, deps.clock)

    # A yes/no we asked for comes before anything else: city confirmations, the
    # out-of-area confirmation, and the read-back.
    pending_kind, _, pending_value = (record.pending_outcome or "").partition(":")
    if pending_kind in ("confirm_city", "out_of_area"):
        _resolve_confirmation(
            plan, fields, pending_kind, pending_value, judge(deps.llm, text), record.market
        )
        return

    if record.pending_field == READBACK:
        if quick(text) == "yes":
            _finish(record, plan, fields)
            return
        # Anything else is first read as a correction ("no, mi ciudad es Valencia"), so
        # a correction costs one model call and no yes/no judging.
        update = reader.get()
        if update is None:
            _could_not_read(record, plan)
            return
        if not _changes_anything(update, fields, today, record.market):
            verdict = judge(deps.llm, text)
            if verdict == "yes":
                _finish(record, plan, fields)
                return
            count = plan.reasks.get(READBACK, 0)
            if count >= 2:
                plan.new_state, plan.reason = State.NEEDS_REVIEW, Reason.UNVALIDATED_FIELD
                plan.reply_id = "close_needs_review"
                plan.pending_field = None
                return
            plan.reasks[READBACK] = count + 1
            plan.reply_id = "readback_correct" if verdict == "no" else "readback_unclear"
            return

    update = reader.get()
    if update is None:
        _could_not_read(record, plan)
        return
    _apply(record, update, plan, fields, today)


def _changes_anything(
    update: TurnUpdate, fields: dict[Field, FieldValue], today: date, market: Market
) -> bool:
    """Does this message change what we hold? "Sí, todo bien: soy Marta, vivo en Madrid..."
    restates answers without changing them, and must still count as a confirmation."""
    for proposal in update.proposed:
        result = validate(proposal.field, proposal.raw, today=today, market=market)
        held = fields.get(proposal.field)
        if decide(result.outcome, 0) in (Next.DISQUALIFY, Next.HAND_OFF, Next.CONFIRM):
            return True  # a retraction, or a city we would have to confirm
        if result.outcome in (Outcome.OK, Outcome.DATE_FAR_OUT) and (
            held is None or result.value != held.value
        ):
            return True
    return False


def _resolve_confirmation(
    plan: _Plan,
    fields: dict[Field, FieldValue],
    kind: str,
    value: str,
    verdict: str,
    market: Market | None = None,
) -> None:
    """A yes/no we asked for: the near-miss city, or the out-of-area confirmation."""
    if kind == "confirm_city" and verdict == "yes":
        _store(plan, fields, Field.CITY, value, value, "ok", note=city_note(value, market))
        _ask_next(plan, fields)
    elif kind == "out_of_area" and verdict == "yes":
        _close_out_of_area(plan, fields, value)
    else:  # "no" or unclear: our reading was wrong or the answer was unreadable
        _fail(plan, fields, Field.CITY, _NO_ANSWER[Field.CITY])


def _apply(
    record: ConversationRecord,
    update: TurnUpdate,
    plan: _Plan,
    fields: dict[Field, FieldValue],
    today: date,
) -> None:
    proposals: dict[Field, ProposedField] = {p.field: p for p in update.proposed}
    answered_pending = False

    for current in FIELD_ORDER:
        proposal = proposals.get(current)
        if proposal is None:
            continue
        if current.value == record.pending_field:
            answered_pending = True
        result = validate(
            current,
            proposal.raw,
            today=today,
            confident=proposal.confidence != "low" and not proposal.ambiguous,
            market=record.market,
        )
        if not _apply_one(plan, fields, current, proposal.raw, result):
            return  # the conversation ended, or a reply is waiting on a confirmation

    if record.pending_field and record.pending_field != READBACK and not answered_pending:
        pending = Field(record.pending_field)
        # Nothing in the message answered what we asked: same path as an unreadable answer.
        if (
            plan.reply_id is None
            and pending not in fields
            and not _fail(plan, fields, pending, _NO_ANSWER[pending])
        ):
            return

    if plan.reply_id is None:
        _ask_next(plan, fields, at_readback=record.pending_field == READBACK, resumed=plan.resumed)


def _apply_one(
    plan: _Plan, fields: dict[Field, FieldValue], current: Field, raw: str, result: Result
) -> bool:
    """Apply one validated answer to the plan. False: stop, the turn has been decided."""
    already = fields.get(current)
    if already is None:
        return _handle(plan, fields, current, raw, result)
    # A field we already hold. A validated, different value is a correction. A result that
    # would end the conversation or needs a yes/no counts too, because "no tengo carnet" at
    # the read-back must disqualify, not be ignored. A merely unreadable restatement is
    # ignored: the model may have misread an aside.
    action = decide(result.outcome, 0)
    if action in (Next.ACCEPT, Next.ACCEPT_WITH_NOTE):
        if result.value != already.value:
            _store(plan, fields, current, result.value, raw, result.outcome.value, note=result.note)
        return True
    if action in (Next.DISQUALIFY, Next.HAND_OFF, Next.CONFIRM):
        return _handle(plan, fields, current, raw, result)
    return True


def _handle(
    plan: _Plan, fields: dict[Field, FieldValue], current: Field, raw: str, result: Result
) -> bool:
    """Apply one validated answer. False: stop processing this message."""
    outcome = result.outcome
    action = decide(outcome, plan.reasks.get(current.value, 0))
    rule = RULES[outcome]
    match action:
        case Next.ACCEPT | Next.ACCEPT_WITH_NOTE:
            _store(plan, fields, current, result.value, raw, outcome.value, note=result.note)
            if current is Field.EXPERIENCE_YEARS and result.value == 0:
                # No experience: there is no platform to ask about.
                _store(plan, fields, Field.EXPERIENCE_PLATFORM, None, "", "skipped")
            return True
        case Next.DISQUALIFY | Next.HAND_OFF:
            state = State.DISQUALIFIED if action is Next.DISQUALIFY else State.NEEDS_REVIEW
            plan.new_state, plan.reason = state, rule.reason
            plan.reply_id = rule.line_id if action is Next.DISQUALIFY else "close_needs_review"
            plan.pending_field = None
            if action is Next.DISQUALIFY:  # a clear No is a real answer: keep it on record
                _store(plan, fields, current, result.value, raw, outcome.value)
            else:  # unreadable or in process: keep what they said, flagged for a human
                _store(plan, fields, current, None, raw, outcome.value, FieldStatus.NEEDS_REVIEW)
            return False
        case Next.CONFIRM:
            # The first question of the turn is the one we send; answers to later fields in
            # the same message are still kept, so the candidate is never asked twice.
            if plan.reply_id is None:
                kind = "confirm_city" if outcome is Outcome.FUZZY_CITY else "out_of_area"
                plan.pending_outcome = f"{kind}:{result.value}"
                plan.pending_field = Field.CITY.value
                plan.reply_id = rule.line_id
                plan.reply_vars = {"city": str(result.value)}
            return True
        case Next.REASK:
            if plan.reply_id is None:
                plan.reasks[current.value] = plan.reasks.get(current.value, 0) + 1
                plan.reply_id = rule.line_id
                plan.pending_field = current.value
            return True
        case Next.MARK_AND_CONTINUE:
            _store(plan, fields, current, None, raw, outcome.value, FieldStatus.NEEDS_REVIEW)
            plan.reasks.pop(current.value, None)
            return True
    raise AssertionError(f"unhandled action {action}")  # pragma: no cover


def _fail(plan: _Plan, fields: dict[Field, FieldValue], current: Field, outcome: Outcome) -> bool:
    """The candidate did not answer the field we asked. Same path as an unreadable answer."""
    return _handle(plan, fields, current, "", Result(outcome))


def _close_out_of_area(plan: _Plan, fields: dict[Field, FieldValue], city: str) -> None:
    """End as disqualified (out of area), at once: no name is asked of someone we cannot offer
    anything. The city is stored as given, marked as outside."""
    plan.new_state, plan.reason = State.DISQUALIFIED, Reason.OUT_OF_AREA
    plan.pending_field = None
    plan.pending_outcome = None
    _store(plan, fields, Field.CITY, city, city, "not_in_service_area", note="outside service area")
    plan.reply_id = "close_out_of_area"


def _store(
    plan: _Plan,
    fields: dict[Field, FieldValue],
    current: Field,
    value: JsonValue,
    raw: str,
    outcome: str,
    status: FieldStatus = FieldStatus.VALID,
    note: str | None = None,
) -> None:
    # Writing a field we already hold is a correction: the old value stays in history.
    source: Literal["candidate", "correction"] = "correction" if current in fields else "candidate"
    item = FieldValue(value=value, status=status, raw=raw, note=note)
    fields[current] = item
    plan.writes.append(FieldWrite(field=current, value=item, source=source, outcome=outcome))
    plan.reasks.pop(current.value, None)


def _ask_next(
    plan: _Plan,
    fields: dict[Field, FieldValue],
    *,
    at_readback: bool = False,
    resumed: bool = False,
) -> None:
    """Ask the first field we do not hold yet; when none is left, read everything back.

    `at_readback`: the read-back was already on the screen when this message arrived. Only then is
    a correction answered with just what changed, and only then does a message that settles nothing
    get a short reminder. Someone who gives the last answer and changes an earlier one in the same
    message has not seen the read-back yet, and must see all of it before they can be qualified.
    """
    for current in FIELD_ORDER:
        if current not in fields:
            plan.pending_field = current.value
            plan.reply_id = ASK_LINE[current]
            return
    plan.pending_field = READBACK
    corrected = at_readback and any(w.source == "correction" for w in plan.writes)
    # After a long silence the summary is shown in full again, so no reminder then.
    reminder = at_readback and not resumed and not corrected
    plan.reply_id = (
        "readback_changed" if corrected else "readback_remind" if reminder else "readback"
    )
    plan.readback_fields = dict(fields)


def _finish(record: ConversationRecord, plan: _Plan, fields: dict[Field, FieldValue]) -> None:
    """The candidate confirmed the read-back. Qualified only if every answer validated."""
    plan.pending_field = None
    if any(v.status is FieldStatus.NEEDS_REVIEW for v in fields.values()):
        plan.new_state, plan.reason = State.NEEDS_REVIEW, Reason.UNVALIDATED_FIELD
        plan.reply_id = "close_needs_review"
        return
    plan.new_state = State.QUALIFIED
    plan.reply_id = "close_qualified"
    plan.reply_vars = {"name": str(fields[Field.NAME].value)}
