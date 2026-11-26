"""Silence, for the simulation: move the clock forward and run the real sweeper.

A simulated applicant who goes quiet does not wait for real hours. The harness moves the
conversation's silence clock back, as if that long had passed, and runs the same sweeper the worker
runs, on that one conversation, so many simulations can run at once without sweeping each other's.
Quiet hours are switched off: what the wall clock says must not change an evaluation.
"""

from uuid import UUID

import psycopg

from sazon_screening.adapters.clock import SystemClock
from sazon_screening.adapters.store_pg import PgStore
from sazon_screening.core.silence import SilencePolicy
from sazon_screening.worker import run_once

POLICY = SilencePolicy(quiet_from=24, quiet_until=0)  # never quiet


def go_quiet(
    store: PgStore, database_url: str, conversation_id: UUID, *, for_good: bool
) -> list[str]:
    """Let the applicant fall silent: stalled, then the reminders. If `for_good`, until they are
    abandoned. Returns the reminders they would have received, in order."""
    stages = [0.3, 5] + ([25, 73] if for_good else [])  # hours of silence at each look
    for hours in stages:
        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute(
                "UPDATE conversations SET pending_since = now() - %s * interval '1 hour' "
                "WHERE id = %s",
                (hours, conversation_id),
            )
        run_once(store, SystemClock(), POLICY, only=conversation_id)
    return [
        m.body
        for m in store.all_messages(conversation_id)
        if m.direction == "out" and (m.line_id or "").startswith("nudge_")
    ]
