"""Postgres store. All SQL lives here.

The write rule (Phase 2 §3): one turn is one transaction, and it only applies if the
conversation is still in the state and version the turn started from. No lock is held
while the model is called; if someone else moved first, the update matches zero rows
and the caller reruns the turn instead of overwriting their work.
"""

import json
import logging
from collections.abc import Callable
from datetime import datetime
from importlib import resources
from typing import Any, Literal, LiteralString, cast
from uuid import UUID, uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from sazon_screening.core.models import (
    FIELD_ORDER,
    READBACK,
    CommitResult,
    ConversationRecord,
    Field,
    FieldValue,
    InboundResult,
    Lang,
    MessageRecord,
    TurnCommit,
)
from sazon_screening.core.silence import Nudge, SilenceAction, Stall
from sazon_screening.core.states import TERMINAL, Reason, State, transition

log = logging.getLogger(__name__)

# Conversations that started in [start, end), either end open.
_WINDOW = (
    "(started_at >= %(start)s OR %(start)s IS NULL) AND (started_at < %(end)s OR %(end)s IS NULL)"
)

# What a recruiter can decide about a finished conversation. Separate from `state`: the agent's
# verdict stays as it was, and the decision sits beside it.
# A conversation that ended with a result, whatever it was (not one that went quiet).
COMPLETED = (State.QUALIFIED, State.DISQUALIFIED, State.NEEDS_REVIEW)
DISPOSITIONS = {"advance": "advanced", "reject": "rejected"}


class ActionRefused(Exception):
    """A recruiter action the rules do not allow. `code` says which rule."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# Two processes migrating at once take this lock in turn, so each migration runs once.
_MIGRATION_LOCK = 7_264_002
_VOICE_LOCK = 7_264_003  # one call counted at a time, so two clicks cannot both take the last slot


def migrate(database_url: str) -> list[str]:
    """Apply the migrations that have not been applied yet. Returns their names."""
    files = sorted(
        resources.files("sazon_screening.adapters.migrations").iterdir(), key=lambda f: f.name
    )
    applied_now: list[str] = []
    with psycopg.connect(database_url) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK,))
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
        )
        done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
        for file in files:
            if not file.name.endswith(".sql") or file.name in done:
                continue
            # Migration files are ours, not user input, so they are safe to run as-is.
            conn.execute(cast(LiteralString, file.read_text()))
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (file.name,))
            applied_now.append(file.name)
    return applied_now


def _json(value: Any) -> Jsonb:
    return Jsonb(value)


def _dumps(value: Any) -> str:
    # A trace is diagnostics: an odd value in it must never fail the turn it describes.
    return json.dumps(value, default=str)


# True for a candidate (c.id) with a conversation that started, ended or had a message on or after
# %(before)s. Used to find expired candidates and again, under the lock, before erasing one.
_ACTIVE_SINCE = (
    "SELECT 1 FROM conversations v WHERE v.candidate_id = c.id AND GREATEST("
    "  v.started_at, COALESCE(v.ended_at, v.started_at), "
    "  COALESCE((SELECT max(m.created_at) FROM messages m WHERE m.conversation_id = v.id), "
    "           v.started_at)) >= %(before)s"
)


def _active_since(conn: Any, candidate_id: UUID, before: datetime) -> bool:
    row = conn.execute(
        "SELECT EXISTS (" + _ACTIVE_SINCE + ") AS active FROM candidates c WHERE c.id = %(id)s",
        {"before": before, "id": candidate_id},
    ).fetchone()
    return bool(row and row["active"])


class PgStore:
    def __init__(self, database_url: str, *, max_size: int = 5) -> None:
        self._pool = ConnectionPool(
            database_url,
            min_size=1,
            max_size=max_size,
            open=True,
            kwargs={"row_factory": dict_row},
        )

    def close(self) -> None:
        self._pool.close()

    # --- conversations ------------------------------------------------------

    def create_conversation(
        self,
        *,
        channel: str,
        market: Literal["es", "mx"],
        phone_e164: str | None = None,
        language: Lang = "es",
    ) -> ConversationRecord:
        with self._pool.connection() as conn, conn.transaction():
            if phone_e164 is None:
                candidate = conn.execute(
                    "INSERT INTO candidates DEFAULT VALUES RETURNING id"
                ).fetchone()
            else:
                candidate = conn.execute(
                    "INSERT INTO candidates (phone_e164) VALUES (%s) "
                    "ON CONFLICT (phone_e164) WHERE phone_e164 IS NOT NULL "
                    "DO UPDATE SET phone_e164 = EXCLUDED.phone_e164 RETURNING id",
                    (phone_e164,),
                ).fetchone()
            assert candidate is not None
            row = conn.execute(
                "INSERT INTO conversations (candidate_id, channel, market, state, language) "
                "VALUES (%s, %s, %s, 'new', %s) RETURNING *",
                (candidate["id"], channel, market, language),
            ).fetchone()
        assert row is not None
        return ConversationRecord.model_validate(row)

    def get_conversation(self, conversation_id: UUID) -> ConversationRecord:
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = %s", (conversation_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"no conversation {conversation_id}")
        return ConversationRecord.model_validate(row)

    # --- messages -----------------------------------------------------------

    def record_inbound(
        self, conversation_id: UUID, channel: str, external_message_id: str, body: str
    ) -> InboundResult:
        with self._pool.connection() as conn, conn.transaction():
            inserted = conn.execute(
                "INSERT INTO messages "
                "(conversation_id, channel, direction, turn, external_message_id, body) "
                "VALUES (%s, %s, 'in', "
                "  (SELECT COALESCE(MAX(turn), 0) + 1 FROM messages "
                "   WHERE conversation_id = %s AND direction = 'in'), %s, %s) "
                "ON CONFLICT (channel, external_message_id) WHERE direction = 'in' DO NOTHING "
                "RETURNING id, turn, created_at",
                (conversation_id, channel, conversation_id, external_message_id, body),
            ).fetchone()
            if inserted is not None:
                return InboundResult(
                    message_id=inserted["id"],
                    turn=inserted["turn"],
                    duplicate=False,
                    processed=False,
                    created_at=inserted["created_at"],
                )
            existing = conn.execute(
                "SELECT m.id, m.turn, m.created_at, m.processed_at, "
                # By delivery key, not by turn number: a nudge is also an outbound message.
                "  (SELECT o.body FROM messages o "
                "   WHERE o.delivery_key = m.conversation_id::text || ':turn:' || m.turn) AS reply "
                "FROM messages m WHERE m.channel = %s AND m.external_message_id = %s "
                "AND m.direction = 'in'",
                (channel, external_message_id),
            ).fetchone()
        assert existing is not None
        return InboundResult(
            message_id=existing["id"],
            turn=existing["turn"],
            duplicate=True,
            processed=existing["processed_at"] is not None,
            created_at=existing["created_at"],
            stored_reply=existing["reply"],
        )

    def recent_messages(self, conversation_id: UUID, limit: int = 8) -> list[MessageRecord]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM (SELECT * FROM messages WHERE conversation_id = %s "
                "ORDER BY created_at DESC, id DESC LIMIT %s) recent "
                "ORDER BY created_at, id",
                (conversation_id, limit),
            ).fetchall()
        return [MessageRecord.model_validate(r) for r in rows]

    # --- the write rule -----------------------------------------------------

    def commit_turn(self, commit: TurnCommit) -> CommitResult:
        if commit.new_state is not None:
            # The one choke point for state changes: raises on anything Phase 1 forbids,
            # before any SQL runs.
            transition(commit.expected_state, commit.new_state)
        new_state = commit.new_state or commit.expected_state
        merged = {w.field.value: w.value.model_dump(mode="json") for w in commit.field_writes}

        with self._pool.connection() as conn, conn.transaction():
            row = conn.execute(
                "UPDATE conversations SET "
                "  state = %s, "
                "  outcome_reason = COALESCE(%s, outcome_reason), "
                "  consented_at = COALESCE(consented_at, %s), "
                "  pending_field = %s, pending_outcome = %s, "
                # The silence clock restarts whenever the assistant says something (a question, or
                # the opening) and stops when the conversation ends. A nudge does not touch it.
                "  pending_since = CASE WHEN %s THEN NULL WHEN %s THEN now() "
                "                       ELSE pending_since END, "
                "  nudges_sent = 0, "
                "  language = %s, market = COALESCE(%s, market), reask_counts = %s, notes = %s, "
                "  flagged = flagged OR %s, "
                "  fields = fields || %s, "
                "  ended_at = CASE WHEN %s THEN now() ELSE ended_at END, "
                "  version = version + 1 "
                "WHERE id = %s AND state = %s AND version = %s "
                "RETURNING *",
                (
                    new_state.value,
                    commit.outcome_reason.value if commit.outcome_reason else None,
                    commit.consented_at,
                    commit.pending_field,
                    commit.pending_outcome,
                    new_state in TERMINAL,
                    commit.outbound is not None,
                    commit.language,
                    commit.market,
                    _json(commit.reask_counts),
                    _json(commit.notes),
                    commit.flagged,
                    _json(merged),
                    new_state in TERMINAL,
                    commit.conversation_id,
                    commit.expected_state.value,
                    commit.expected_version,
                ),
            ).fetchone()
            if row is None:
                return CommitResult(ok=False)  # someone else moved first; nothing written

            if commit.new_state is not None:
                conn.execute(
                    "INSERT INTO transitions "
                    "(conversation_id, from_state, to_state, trigger, actor) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (
                        commit.conversation_id,
                        commit.expected_state.value,
                        commit.new_state.value,
                        commit.trigger,
                        commit.actor,
                    ),
                )
            for write in commit.field_writes:
                conn.execute(
                    "INSERT INTO field_history "
                    "(conversation_id, field, value, status, source, outcome, message_id) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (
                        commit.conversation_id,
                        write.field.value,
                        _json(write.value.value),
                        write.value.status.value,
                        write.source,
                        write.outcome,
                        commit.inbound_message_id,
                    ),
                )
            if commit.outbound is not None:
                # The turn number is the inbound message's; the opening has no inbound
                # and is turn 0. A retried send hits the delivery-key index: a no-op.
                conn.execute(
                    "INSERT INTO messages (conversation_id, channel, direction, turn, "
                    "delivery_key, body, line_id, language) "
                    "VALUES (%s, %s, 'out', "
                    "  COALESCE((SELECT turn FROM messages WHERE id = %s), 0), %s, %s, %s, %s) "
                    "ON CONFLICT (delivery_key) WHERE delivery_key IS NOT NULL DO NOTHING",
                    (
                        commit.conversation_id,
                        row["channel"],
                        commit.inbound_message_id,
                        commit.outbound.delivery_key,
                        commit.outbound.body,
                        commit.outbound.line_id,
                        commit.outbound.language,
                    ),
                )
            if commit.trace is not None and commit.inbound_message_id is not None:
                conn.execute(
                    "INSERT INTO turn_traces (conversation_id, message_id, turn, trace) "
                    "VALUES (%s, %s, (SELECT turn FROM messages WHERE id = %s), %s)",
                    (
                        commit.conversation_id,
                        commit.inbound_message_id,
                        commit.inbound_message_id,
                        Jsonb(commit.trace, dumps=_dumps),
                    ),
                )
            if commit.inbound_message_id is not None:
                conn.execute(
                    "UPDATE messages SET processed_at = now() WHERE id = %s",
                    (commit.inbound_message_id,),
                )
            if commit.erase_candidate_text:
                # Every message they sent, including an earlier unclear answer. Our own lines stay.
                conn.execute(
                    "UPDATE messages SET body = '' WHERE conversation_id = %s AND direction = 'in'",
                    (commit.conversation_id,),
                )
        return CommitResult(ok=True, record=ConversationRecord.model_validate(row))

    # --- erasure and retention ------------------------------------------------------------

    def erase_candidate(
        self, candidate_id: UUID, *, actor: str, reason: str
    ) -> dict[str, int] | None:
        """Remove everything held about a candidate and leave one audit event saying so.

        Their conversations, messages, answers, history, transitions and traces go, and so does the
        candidate row (the phone with it), all in one transaction: either everything is gone and the
        event is written, or nothing changed. Returns how many rows went from each table, or None
        when there is no such candidate (so erasing twice leaves one event, not two).
        """
        with self._pool.connection() as conn, conn.transaction():
            return self._erase(conn, candidate_id, actor=actor, reason=reason)

    def _erase(
        self,
        conn: Any,
        candidate_id: UUID,
        *,
        actor: str,
        reason: str,
        expired_before: datetime | None = None,
    ) -> dict[str, int] | None:
        found = conn.execute(
            "SELECT id FROM candidates WHERE id = %s FOR UPDATE", (candidate_id,)
        ).fetchone()
        if found is None:
            return None
        # Locked, so a turn in flight finishes first or finds the conversation gone.
        conn.execute(
            "SELECT id FROM conversations WHERE candidate_id = %s FOR UPDATE", (candidate_id,)
        )
        if expired_before is not None and _active_since(conn, candidate_id, expired_before):
            return None  # they came back between the lookup and the lock: leave them alone
        # Children before parents: history points at messages, everything at conversations.
        removed: dict[str, int] = {}
        removed["turn_traces"] = conn.execute(
            "DELETE FROM turn_traces WHERE conversation_id IN "
            "(SELECT id FROM conversations WHERE candidate_id = %s)",
            (candidate_id,),
        ).rowcount
        removed["field_history"] = conn.execute(
            "DELETE FROM field_history WHERE conversation_id IN "
            "(SELECT id FROM conversations WHERE candidate_id = %s)",
            (candidate_id,),
        ).rowcount
        removed["transitions"] = conn.execute(
            "DELETE FROM transitions WHERE conversation_id IN "
            "(SELECT id FROM conversations WHERE candidate_id = %s)",
            (candidate_id,),
        ).rowcount
        removed["messages"] = conn.execute(
            "DELETE FROM messages WHERE conversation_id IN "
            "(SELECT id FROM conversations WHERE candidate_id = %s)",
            (candidate_id,),
        ).rowcount
        removed["conversations"] = conn.execute(
            "DELETE FROM conversations WHERE candidate_id = %s", (candidate_id,)
        ).rowcount
        conn.execute("DELETE FROM candidates WHERE id = %s", (candidate_id,))
        conn.execute(
            "INSERT INTO audit_events (action, actor, candidate_id, detail) "
            "VALUES ('erased', %s, %s, %s)",
            (actor, candidate_id, Jsonb({"reason": reason, "removed": removed})),
        )
        return removed

    def expired_candidates(self, before: datetime, limit: int = 100) -> list[UUID]:
        """Candidates whose last activity, in any conversation, is older than `before`.

        Activity is the latest of a conversation's start, end and last message, so a candidate who
        came back last week is not expired because their first application is old.
        """
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT c.id FROM candidates c WHERE c.created_at < %(before)s "
                "AND NOT EXISTS (" + _ACTIVE_SINCE + ") ORDER BY c.created_at LIMIT %(limit)s",
                {"before": before, "limit": limit},
            ).fetchall()
        return [row["id"] for row in rows]

    def purge_expired(self, before: datetime, *, limit: int = 100) -> list[UUID]:
        """Erase every expired candidate, each in its own transaction (one failing row does not
        stop the rest). Returns the candidates erased."""
        done: list[UUID] = []
        for candidate_id in self.expired_candidates(before, limit):
            try:
                with self._pool.connection() as conn, conn.transaction():
                    if (
                        self._erase(
                            conn,
                            candidate_id,
                            actor="worker",
                            reason="retention",
                            expired_before=before,
                        )
                        is not None
                    ):
                        done.append(candidate_id)
            except Exception:  # noqa: BLE001 - one bad row must not stop the rest
                log.exception("could not purge candidate %s", candidate_id)
        return done

    # --- recruiter actions ----------------------------------------------------------------

    def apply_action(
        self,
        conversation_id: UUID,
        *,
        request_id: str,
        action: str,
        actor: str,
        field: Field | None = None,
        value: FieldValue | None = None,
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Advance or reject a finished conversation, or override one of its fields.

        One transaction: lock the conversation, look the request id up, check the rules, change
        the record, write the audit row. A request id already used for the same action on the same
        conversation (and field) is a replay: nothing changes and the stored outcome comes back. The
        same id for anything else is refused. The audit row holds the action and the field name,
        never the new value; the value and the recruiter's reason go to `field_history`, which an
        erasure removes. An override needs a reason.

        Raises KeyError for an unknown conversation and ActionRefused for a broken rule.
        """
        if action == "override" and not (reason and reason.strip()):
            raise ValueError("an override needs a reason")
        with self._pool.connection() as conn, conn.transaction():
            row = conn.execute(
                "SELECT * FROM conversations WHERE id = %s FOR UPDATE", (conversation_id,)
            ).fetchone()
            if row is None:
                raise KeyError(conversation_id)
            record = ConversationRecord.model_validate(row)
            wanted = {"field": field.value} if field is not None else {}
            seen = conn.execute(
                "SELECT conversation_id, action, detail FROM audit_events WHERE request_id = %s",
                (request_id,),
            ).fetchone()
            if seen is not None:
                same = (
                    seen["conversation_id"] == conversation_id
                    and seen["action"] == action
                    and seen["detail"].get("field") == wanted.get("field")
                )
                if not same:
                    raise ActionRefused("request_reused")
                return {"replayed": True, "disposition": record.disposition}

            if record.state not in TERMINAL:
                raise ActionRefused("not_finished")
            if record.consented_at is None:
                raise ActionRefused("no_consent")

            detail: dict[str, Any] = dict(wanted)
            if action in DISPOSITIONS:
                target = DISPOSITIONS[action]
                if record.disposition == target:
                    raise ActionRefused("already")
                detail |= {"from": record.disposition, "to": target}
                conn.execute(
                    "UPDATE conversations SET disposition = %s, version = version + 1 "
                    "WHERE id = %s",
                    (target, conversation_id),
                )
            elif action == "override" and field is not None and value is not None:
                conn.execute(
                    "UPDATE conversations SET fields = fields || %s, version = version + 1 "
                    "WHERE id = %s",
                    (
                        _json({field.value: value.model_dump(mode="json")}),
                        conversation_id,
                    ),
                )
                conn.execute(
                    "INSERT INTO field_history "
                    "(conversation_id, field, value, status, source, outcome, reason) "
                    "VALUES (%s, %s, %s, %s, 'recruiter', 'override', %s)",
                    (
                        conversation_id,
                        field.value,
                        _json(value.value),
                        value.status.value,
                        (reason or "").strip(),
                    ),
                )
            else:
                raise ValueError(f"unknown action {action!r}")

            inserted = conn.execute(
                "INSERT INTO audit_events "
                "(action, actor, candidate_id, conversation_id, request_id, detail) "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (request_id) WHERE request_id IS NOT NULL DO NOTHING RETURNING id",
                (action, actor, record.candidate_id, conversation_id, request_id, Jsonb(detail)),
            ).fetchone()
            if inserted is None:  # the same id raced in for another conversation
                raise ActionRefused("request_reused")
            after = conn.execute(
                "SELECT disposition FROM conversations WHERE id = %s", (conversation_id,)
            ).fetchone()
        return {"replayed": False, "disposition": after["disposition"] if after else None}

    def conversation_audit(self, conversation_id: UUID) -> list[dict[str, Any]]:
        with self._pool.connection() as conn:
            return conn.execute(
                "SELECT at, action, actor, detail FROM audit_events "
                "WHERE conversation_id = %s ORDER BY id",
                (conversation_id,),
            ).fetchall()

    def audit_events(self, candidate_id: UUID | None = None) -> list[dict[str, Any]]:
        with self._pool.connection() as conn:
            return conn.execute(
                "SELECT id, at, action, actor, candidate_id, detail FROM audit_events "
                "WHERE (%s::uuid IS NULL OR candidate_id = %s) ORDER BY id",
                (candidate_id, candidate_id),
            ).fetchall()

    # --- read side, for the web views (not part of the core Store protocol) --------------

    def list_conversations(
        self, state: str | None = None, limit: int = 200
    ) -> list[ConversationRecord]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM conversations WHERE (%s::text IS NULL OR state = %s) "
                "ORDER BY started_at DESC LIMIT %s",
                (state, state, limit),
            ).fetchall()
        return [ConversationRecord.model_validate(r) for r in rows]

    def record_spoken(self, conversation_id: UUID, body: str, line_id: str, language: str) -> None:
        """A line the voice said that is not a reply to anything (a hand-over, "are you still
        there?"), so the transcript shows everything the caller heard."""
        with self._pool.connection() as conn:
            conn.execute(
                "INSERT INTO messages (conversation_id, channel, direction, turn, delivery_key, "
                "  body, line_id, language) VALUES (%s, 'voice', 'out', 0, %s, %s, %s, %s)",
                (conversation_id, f"{conversation_id}:spoken:{uuid4()}", body, line_id, language),
            )

    def set_language(self, conversation_id: UUID, language: str) -> None:
        """The language the conversation is held in now. A call changes it only after the caller
        agreed to a hand-over, never because of a word in a message."""
        with self._pool.connection() as conn:
            conn.execute(
                "UPDATE conversations SET language = %s, version = version + 1 WHERE id = %s",
                (language, conversation_id),
            )

    def start_voice_call(self, conversation_id: UUID, daily_cap: int) -> bool:
        """Count one more call today, unless today's cap is used up. Every call spends speech and
        model credit, so the page cannot start more than this many in a day (UTC)."""
        with self._pool.connection() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_VOICE_LOCK,))
            today = conn.execute(
                "SELECT count(*) AS n FROM voice_calls WHERE started_at >= date_trunc('day', now())"
            ).fetchone()
            if today is not None and today["n"] >= daily_cap:
                return False
            conn.execute(
                "INSERT INTO voice_calls (conversation_id) VALUES (%s)", (conversation_id,)
            )
        return True

    def spoken(self, conversation_ids: list[UUID]) -> set[UUID]:
        """Which of these conversations had anything said on a call. A chat that went on by voice
        for a while counts: the recruiter wants to know a person was heard, not only read."""
        if not conversation_ids:
            return set()
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT DISTINCT conversation_id FROM messages "
                "WHERE channel = 'voice' AND conversation_id = ANY(%s)",
                (conversation_ids,),
            ).fetchall()
        return {r["conversation_id"] for r in rows}

    def analytics(
        self, start: datetime | None = None, end: datetime | None = None
    ) -> dict[str, Any]:
        """Numbers for the recruiter's strip, from SQL over the conversations that started in
        `[start, end)` (either end may be open). Counts first, rates only when there is something to
        divide by. The agent's outcome is what is counted: a recruiter's advance or reject, and
        a candidate erased since, change nothing here (an erased candidate is simply gone)."""
        args = {"start": start, "end": end}
        done = tuple(s.value for s in COMPLETED)
        with self._pool.connection() as conn:
            by_state = {
                r["state"]: r["n"]
                for r in conn.execute(
                    "SELECT state, count(*) AS n FROM conversations WHERE "
                    + _WINDOW
                    + " GROUP BY state",
                    args,
                ).fetchall()
            }
            duration = conn.execute(
                "SELECT count(*) AS n, "
                "  avg(extract(epoch FROM ended_at - started_at)) AS average, "
                "  percentile_cont(0.5) WITHIN GROUP "
                "    (ORDER BY extract(epoch FROM ended_at - started_at)) AS median "
                "FROM conversations WHERE " + _WINDOW + " AND state = ANY(%(done)s) "
                "AND ended_at IS NOT NULL",
                {**args, "done": list(done)},
            ).fetchone()
            # Where applicants went quiet: for good (abandoned), and right now (they may return).
            stages = conn.execute(
                "SELECT state, "
                "  CASE WHEN consented_at IS NULL THEN 'consent' "
                "       ELSE COALESCE(pending_field, 'other') END AS stage, count(*) AS n "
                "FROM conversations WHERE " + _WINDOW + " AND state IN ('abandoned', 'stalled') "
                "GROUP BY 1, 2",
                args,
            ).fetchall()
            reasons = conn.execute(
                "SELECT outcome_reason AS reason, count(*) AS n "
                "FROM conversations WHERE " + _WINDOW + " AND state = 'disqualified' "
                "GROUP BY 1 ORDER BY n DESC, reason",
                args,
            ).fetchall()
        started = sum(by_state.values())
        completed = sum(by_state.get(s, 0) for s in done)
        dropped: dict[str, dict[str, int]] = {}
        for row in stages:
            kind = "abandoned" if row["state"] == "abandoned" else "quiet"
            dropped.setdefault(row["stage"], {"abandoned": 0, "quiet": 0})[kind] = row["n"]
        order = ["consent", *(f.value for f in FIELD_ORDER), READBACK, "confirm", "other"]
        return {
            "started": started,
            "completed": completed,
            "completion_rate": completed / started if started else None,
            "by_state": by_state,
            "duration": {
                "count": duration["n"] if duration else 0,
                "average_s": float(duration["average"])
                if duration and duration["average"] is not None
                else None,
                "median_s": float(duration["median"])
                if duration and duration["median"] is not None
                else None,
            },
            "drop_off": [
                {"stage": stage, **dropped[stage]}
                for stage in sorted(
                    dropped, key=lambda x: order.index(x) if x in order else len(order)
                )
            ],
            "disqualified": [
                {"reason": r["reason"] or "unknown", "count": r["n"]} for r in reasons
            ],
        }

    def state_counts(self) -> dict[str, int]:
        with self._pool.connection() as conn:
            rows = conn.execute("SELECT state, count(*) AS n FROM conversations GROUP BY state")
            return {r["state"]: r["n"] for r in rows.fetchall()}

    def all_messages(self, conversation_id: UUID) -> list[MessageRecord]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = %s ORDER BY created_at, id",
                (conversation_id,),
            ).fetchall()
        return [MessageRecord.model_validate(r) for r in rows]

    def transitions(self, conversation_id: UUID) -> list[dict[str, Any]]:
        with self._pool.connection() as conn:
            return conn.execute(
                "SELECT from_state, to_state, trigger, actor, at FROM transitions "
                "WHERE conversation_id = %s ORDER BY id",
                (conversation_id,),
            ).fetchall()

    def field_history(self, conversation_id: UUID) -> list[dict[str, Any]]:
        with self._pool.connection() as conn:
            return conn.execute(
                "SELECT field, value, status, source, outcome, reason, at FROM field_history "
                "WHERE conversation_id = %s ORDER BY id",
                (conversation_id,),
            ).fetchall()

    def traces(self, conversation_id: UUID) -> list[dict[str, Any]]:
        with self._pool.connection() as conn:
            return conn.execute(
                "SELECT turn, message_id, trace, created_at FROM turn_traces "
                "WHERE conversation_id = %s ORDER BY turn, id",
                (conversation_id,),
            ).fetchall()

    # --- silence: the sweeper's side ---------------------------------------------------------

    def sweep(
        self,
        decide: Callable[[ConversationRecord], SilenceAction | None],
        *,
        due_before: datetime,
        in_flight_after: datetime,
        limit: int = 50,
        only: UUID | None = None,
    ) -> list[tuple[UUID, SilenceAction]]:
        """Apply `decide` to the conversations that have waited on an applicant since `due_before`.

        Each conversation is claimed with `FOR UPDATE SKIP LOCKED` in its own transaction, so two
        workers can never act on the same one and a bad row cannot roll back the rest. A
        conversation with an inbound message that arrived after `in_flight_after` and is not yet
        processed is skipped: a turn is running for it, and stalling or abandoning it now would
        pull the rug from under the reply the applicant is about to get.
        """
        with self._pool.connection() as conn:
            ids = [
                row["id"]
                for row in conn.execute(
                    "SELECT c.id FROM conversations c "
                    "WHERE c.state IN ('in_progress', 'stalled') "
                    "  AND c.pending_since IS NOT NULL AND c.pending_since <= %s "
                    "  AND (%s::uuid IS NULL OR c.id = %s) "
                    "  AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.conversation_id = c.id "
                    "    AND m.direction = 'in' AND m.processed_at IS NULL AND m.created_at > %s) "
                    "ORDER BY c.pending_since LIMIT %s",
                    (due_before, only, only, in_flight_after, limit),
                ).fetchall()
            ]
        done: list[tuple[UUID, SilenceAction]] = []
        for conversation_id in ids:
            try:
                with self._pool.connection() as conn, conn.transaction():
                    row = conn.execute(
                        "SELECT * FROM conversations WHERE id = %s FOR UPDATE SKIP LOCKED",
                        (conversation_id,),
                    ).fetchone()
                    if row is None:  # another worker has it, or it is gone
                        continue
                    record = ConversationRecord.model_validate(row)
                    action = decide(record)  # on the row as it is now, under the lock
                    if action is None:
                        continue
                    self._apply_silence(conn, record, action)
                    done.append((conversation_id, action))
            except Exception:  # noqa: BLE001 - one bad row must not stop the rest of the sweep
                log.exception("could not sweep conversation %s", conversation_id)
        return done

    def _apply_silence(self, conn: Any, record: ConversationRecord, action: SilenceAction) -> None:
        if isinstance(action, Nudge):
            assert record.pending_since is not None
            # One per silence: the key carries the moment the question was asked, so a second
            # silence later gets its own nudges, and a retry of this one is a no-op.
            episode = int(record.pending_since.timestamp() * 1000)
            conn.execute(
                "INSERT INTO messages (conversation_id, channel, direction, turn, delivery_key, "
                "  body, line_id, language) VALUES (%s, %s, 'out', 0, %s, %s, %s, %s) "
                "ON CONFLICT (delivery_key) WHERE delivery_key IS NOT NULL DO NOTHING",
                (
                    record.id,
                    record.channel,
                    f"{record.id}:nudge:{episode}:{action.index}",
                    action.body,
                    action.line_id,
                    action.language,
                ),
            )
            changed = conn.execute(
                "UPDATE conversations SET nudges_sent = nudges_sent + %s, version = version + 1 "
                "WHERE id = %s AND version = %s",
                (action.skipped + 1, record.id, record.version),
            )
            assert changed.rowcount == 1, "the conversation row is locked: nobody else moved it"
            return
        target = State.STALLED if isinstance(action, Stall) else State.ABANDONED
        transition(record.state, target)  # raises on anything Phase 1 forbids
        reason = Reason.SILENCE.value if target is State.ABANDONED else None
        changed = conn.execute(
            "UPDATE conversations SET state = %s, version = version + 1, "
            "  outcome_reason = COALESCE(%s, outcome_reason), "
            "  ended_at = CASE WHEN %s THEN now() ELSE ended_at END, "
            "  pending_since = CASE WHEN %s THEN NULL ELSE pending_since END "
            "WHERE id = %s AND state = %s AND version = %s",
            (
                target.value,
                reason,
                target in TERMINAL,
                target in TERMINAL,
                record.id,
                record.state.value,
                record.version,
            ),
        )
        assert changed.rowcount == 1, "the conversation row is locked: nobody else moved it"
        conn.execute(
            "INSERT INTO transitions (conversation_id, from_state, to_state, trigger, actor) "
            "VALUES (%s, %s, %s, 'silence', 'worker')",
            (record.id, record.state.value, target.value),
        )
