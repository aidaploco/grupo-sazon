"""What to do about an applicant who has gone quiet. Pure rules: no clock, no database.

The clock starts when the assistant last asked something (`pending_since`) and is not restarted by a
nudge, so the schedule is measured from the question, as Phase 1 §6 says. The sweeper hands each
due conversation to `decide` and applies whatever comes back.

    in_progress  --10 min without a reply-->  stalled      (internal, nothing is sent)
    stalled      --about 4 h, about 24 h-->   a nudge      (never 21:00 to 08:00 local)
    stalled      --72 h-->                    abandoned    (internal, nothing is sent)

A reply to a stalled conversation resumes it (handled in turn.py, not here). Nothing is sent before
the applicant has consented: until then we have no permission to keep contacting them.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sazon_screening.core.lines import LINES, line
from sazon_screening.core.models import ConversationRecord, Lang, Market
from sazon_screening.core.states import State

_TZ: dict[Market, ZoneInfo] = {
    "es": ZoneInfo("Europe/Madrid"),
    "mx": ZoneInfo("America/Mexico_City"),
}


@dataclass(frozen=True)
class SilencePolicy:
    stall_after: timedelta = timedelta(minutes=10)
    nudge_after: tuple[timedelta, ...] = (timedelta(hours=4), timedelta(hours=24))
    abandon_after: timedelta = timedelta(hours=72)
    # A nudge is sent late if it fell in quiet hours or the worker was down, but not after this much
    # time has passed: a "last reminder" arriving without the first one would be odd.
    grace: timedelta = timedelta(hours=12)
    quiet_from: int = 21  # local hour, inclusive
    quiet_until: int = 8  # local hour, exclusive

    def __post_init__(self) -> None:
        for number in range(1, len(self.nudge_after) + 1):
            if f"nudge_{number}" not in LINES["es"]:
                raise ValueError(f"there is no wording for nudge {number}")
        if list(self.nudge_after) != sorted(self.nudge_after):
            raise ValueError("nudges must be in order")


@dataclass(frozen=True)
class Stall:
    pass


@dataclass(frozen=True)
class Nudge:
    index: int  # 1 for the first nudge, 2 for the second
    skipped: int  # earlier nudges whose time passed unsent (the worker was down); counted as sent
    line_id: str
    body: str
    language: Lang


@dataclass(frozen=True)
class Abandon:
    pass


SilenceAction = Stall | Nudge | Abandon


def in_quiet_hours(now: datetime, market: Market, policy: SilencePolicy) -> bool:
    hour = now.astimezone(_TZ[market]).hour
    return hour >= policy.quiet_from or hour < policy.quiet_until


def decide(
    record: ConversationRecord, now: datetime, policy: SilencePolicy
) -> SilenceAction | None:
    """The one thing to do about this conversation now, or None."""
    if record.state not in (State.IN_PROGRESS, State.STALLED) or record.pending_since is None:
        return None
    silent = now - record.pending_since
    if record.state is State.IN_PROGRESS:
        return Stall() if silent >= policy.stall_after else None

    if silent >= policy.abandon_after:
        return Abandon()
    if record.consented_at is None:
        return None  # no permission yet to contact them; they simply wait to be abandoned
    sent = record.nudges_sent
    for index in range(sent, len(policy.nudge_after)):
        due = policy.nudge_after[index]
        if silent >= due + policy.grace:
            continue  # its moment has gone
        if silent < due or in_quiet_hours(now, record.market, policy):
            return None
        line_id = f"nudge_{index + 1}"
        body = line(line_id, record.language, market=record.market)
        return Nudge(index + 1, index - sent, line_id, body, record.language)
    return None
