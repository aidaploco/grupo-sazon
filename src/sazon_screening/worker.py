"""The sweeper: `python -m sazon_screening.worker`.

Every few seconds it asks the store for conversations whose applicant has gone quiet and applies the
rules in `core/silence.py`: stall them, nudge them, abandon them. It keeps no timers and no state of
its own. Everything it needs is in the database, so it can be stopped, restarted or run twice, and
two copies never act on the same conversation (the store claims each with `FOR UPDATE SKIP LOCKED`).

It needs only DATABASE_URL: it sends nothing itself, it writes the nudge into the conversation.
How a nudge reaches the applicant is the channel's business: the web chat shows it the next time it
polls.
"""

import argparse
import logging
import signal
import threading
import time
from datetime import timedelta
from uuid import UUID

from sazon_screening.adapters.clock import SystemClock
from sazon_screening.adapters.store_pg import PgStore, migrate
from sazon_screening.core.ports import Clock
from sazon_screening.core.silence import SilenceAction, SilencePolicy, decide
from sazon_screening.settings import Settings, get_settings

log = logging.getLogger("sazon_screening.worker")

# A message that arrived this recently and is not yet processed means a turn is running for it.
IN_FLIGHT = timedelta(seconds=60)


def silence_policy(settings: Settings) -> SilencePolicy:
    return SilencePolicy(
        stall_after=timedelta(minutes=settings.stall_after_minutes),
        nudge_after=tuple(timedelta(hours=h) for h in settings.nudge_after_hours),
        abandon_after=timedelta(hours=settings.abandon_after_hours),
        quiet_from=settings.quiet_hours_start,
        quiet_until=settings.quiet_hours_end,
    )


def run_once(
    store: PgStore,
    clock: Clock,
    policy: SilencePolicy,
    *,
    limit: int = 100,
    only: UUID | None = None,
) -> list[tuple[UUID, SilenceAction]]:
    """One pass: whatever is due right now (or only `only`, for a harness driving one at a time)."""
    now = clock.now()
    done = store.sweep(
        lambda record: decide(record, now, policy),
        due_before=now - policy.stall_after,
        in_flight_after=now - IN_FLIGHT,
        limit=limit,
        only=only,
    )
    for conversation_id, action in done:
        log.info("%s: %s", conversation_id, type(action).__name__.lower())
    return done


def run_retention(store: PgStore, clock: Clock, retention_days: int) -> list[UUID]:
    """Erase the candidates idle for `retention_days`. Each gets one audit event."""
    done = store.purge_expired(clock.now() - timedelta(days=retention_days))
    for candidate_id in done:
        log.info("%s: erased by retention", candidate_id)
    return done


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stall, nudge and abandon silent conversations.")
    parser.add_argument("--once", action="store_true", help="one pass, then exit")
    parser.add_argument("--interval", type=float, default=None, help="seconds between passes")
    args = parser.parse_args(argv)

    settings = get_settings()
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(name)s %(message)s")
    policy = silence_policy(settings)
    interval = args.interval or settings.worker_interval_s
    migrate(settings.database_url)
    store = PgStore(settings.database_url)
    stop = threading.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        signal.signal(name, lambda *_: stop.set())
    log.info("sweeping every %.0fs: %s", interval, policy)
    try:
        next_retention = 0.0  # monotonic time; the first pass runs at once
        while True:
            clock = SystemClock()
            run_once(store, clock, policy)
            if args.once or time.monotonic() >= next_retention:
                try:
                    run_retention(store, clock, settings.retention_days)
                except Exception:  # noqa: BLE001 - expiry failing must not stop the nudges
                    log.exception("retention pass failed")
                next_retention = time.monotonic() + settings.retention_every_s
            if args.once or stop.wait(interval):
                return 0
    finally:
        store.close()


if __name__ == "__main__":
    raise SystemExit(main())
