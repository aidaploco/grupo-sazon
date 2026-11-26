"""Postgres store. All SQL lives here.

The write rule (Phase 2 §3): one turn is one transaction, and it only applies if the
conversation is still in the state and version the turn started from. No lock is held
while the model is called; if someone else moved first, the update matches zero rows
and the caller reruns the turn instead of overwriting their work.
"""

import json
from importlib import resources
from typing import Any, Literal, LiteralString, cast
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from sazon_screening.core.models import (
    CommitResult,
    ConversationRecord,
    InboundResult,
    Lang,
    MessageRecord,
    TurnCommit,
)
from sazon_screening.core.states import TERMINAL, transition

# Two processes migrating at once take this lock in turn, so each migration runs once.
_MIGRATION_LOCK = 7_264_002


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
                "  (SELECT o.body FROM messages o WHERE o.conversation_id = m.conversation_id "
                "   AND o.direction = 'out' AND o.turn = m.turn) AS reply "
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
                "  pending_since = CASE WHEN %s::text IS NULL THEN NULL ELSE now() END, "
                "  language = %s, reask_counts = %s, notes = %s, "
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
                    commit.pending_field,
                    commit.language,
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
                "SELECT field, value, status, source, outcome, at FROM field_history "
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
