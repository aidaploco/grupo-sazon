"""What happens when a candidate's answer is checked.

Every check ends in an `Outcome`. This file is the one table that says, for each
outcome, which fixed line the candidate hears, whether we may ask again, and what
the code does next. The model never decides any of it.

Why a table here and not logic inside each validator: validators only classify an
answer ("this is a clear No", "this is unreadable"). What a No *means* (disqualify,
ask again, hand to a human) is policy, and policy is easier to review, change and
test when it sits in one place. `test_outcomes.py` fails if a new Outcome is added
without a rule, so an answer can never be classified and then have no consequence.
"""

from dataclasses import dataclass
from enum import StrEnum

from sazon_screening.core.states import Reason

# Phase 1 §3 said two. Orbio's screening runs without a person in the conversation, so the
# model gets more chances to settle an unclear answer itself (raised to four, 2026-11-24).
MAX_REASKS = 4


class Outcome(StrEnum):
    OK = "ok"
    DATE_FAR_OUT = "date_far_out"  # valid, but over 60 days away: noted for the recruiter
    LICENCE_NO = "licence_no"
    LICENCE_IN_PROCESS = "licence_in_process"  # "en trámite", or a foreign licence
    AMBIGUOUS_LICENCE = "ambiguous_licence"  # "tengo moto pero no carnet": which vehicle?
    UNREADABLE_LICENCE = "unreadable_licence"
    FUZZY_CITY = "fuzzy_city"  # close to a service city: confirm it
    NOT_IN_SERVICE_AREA = "not_in_service_area"  # clearly a city, clearly not ours
    UNREADABLE_CITY = "unreadable_city"
    INVALID_NAME = "invalid_name"
    AMBIGUOUS_AVAILABILITY = "ambiguous_availability"
    AMBIGUOUS_SCHEDULE = "ambiguous_schedule"
    INVALID_EXPERIENCE = "invalid_experience"
    INVALID_START_DATE = "invalid_start_date"
    DATE_IN_PAST = "date_in_past"


class Next(StrEnum):
    """What the code does with an outcome."""

    ACCEPT = "accept"  # store the value, move to the next question
    ACCEPT_WITH_NOTE = "accept_with_note"  # store it and flag it for the recruiter
    REASK = "reask"  # ask the same field again, rephrased
    CONFIRM = "confirm"  # echo our reading back and wait for yes/no
    DISQUALIFY = "disqualify"  # end the conversation as disqualified
    HAND_OFF = "hand_off"  # end the conversation as needs_review
    MARK_AND_CONTINUE = "mark_and_continue"  # keep the field as unvalidated, move on


@dataclass(frozen=True)
class Rule:
    next: Next
    # The line shown for this outcome. None when the next question is enough.
    line_id: str | None = None
    # How many times we may re-ask before `next` stops applying. Only for REASK.
    max_reasks: int = 0
    # What happens once the re-asks are used up. Only for REASK.
    on_exhausted: Next | None = None
    # The recorded reason when this rule ends the conversation (directly, or on
    # exhaustion). None for rules that never end it.
    reason: Reason | None = None


RULES: dict[Outcome, Rule] = {
    Outcome.OK: Rule(Next.ACCEPT),
    Outcome.DATE_FAR_OUT: Rule(Next.ACCEPT_WITH_NOTE),
    # Licence. Phase 1 puts it first because it is the cheapest disqualifier.
    Outcome.LICENCE_NO: Rule(Next.DISQUALIFY, "close_no_licence", reason=Reason.NO_LICENCE),
    Outcome.LICENCE_IN_PROCESS: Rule(
        Next.HAND_OFF, "close_needs_review", reason=Reason.LICENCE_IN_PROCESS
    ),
    # Two clarifying questions: we know exactly what we need to know, so this stays short.
    Outcome.AMBIGUOUS_LICENCE: Rule(
        Next.REASK,
        "reask_licence_vehicle",
        max_reasks=2,
        on_exhausted=Next.HAND_OFF,
        reason=Reason.AMBIGUOUS_LICENCE,
    ),
    # An unreadable licence or city hands off at once after the re-asks (Phase 1 §3):
    # we cannot qualify someone without them, and guessing is not allowed.
    Outcome.UNREADABLE_LICENCE: Rule(
        Next.REASK,
        "reask_licence",
        max_reasks=MAX_REASKS,
        on_exhausted=Next.HAND_OFF,
        reason=Reason.UNREADABLE_LICENCE,
    ),
    # City. A fuzzy match is confirmed once; a clear out-of-area city is confirmed
    # once, then we ask the name and close.
    Outcome.FUZZY_CITY: Rule(Next.CONFIRM, "confirm_city"),
    Outcome.NOT_IN_SERVICE_AREA: Rule(Next.CONFIRM, "confirm_out_of_area"),
    Outcome.UNREADABLE_CITY: Rule(
        Next.REASK,
        "reask_city",
        max_reasks=MAX_REASKS,
        on_exhausted=Next.HAND_OFF,
        reason=Reason.UNREADABLE_CITY,
    ),
    # Every other field: after the re-asks, mark it unvalidated and keep going. The
    # conversation then ends as needs_review, never qualified (Phase 1 §3).
    Outcome.INVALID_NAME: Rule(
        Next.REASK,
        "reask_name",
        max_reasks=MAX_REASKS,
        on_exhausted=Next.MARK_AND_CONTINUE,
        reason=Reason.UNVALIDATED_FIELD,
    ),
    Outcome.AMBIGUOUS_AVAILABILITY: Rule(
        Next.REASK,
        "reask_availability",
        # Short on purpose: "just a one-time gig" fits no option, and asking again will not
        # change that. Two tries, then the recruiter gets their words and the chat moves on.
        max_reasks=2,
        on_exhausted=Next.MARK_AND_CONTINUE,
        reason=Reason.UNVALIDATED_FIELD,
    ),
    Outcome.AMBIGUOUS_SCHEDULE: Rule(
        Next.REASK,
        "reask_schedule",
        max_reasks=MAX_REASKS,
        on_exhausted=Next.MARK_AND_CONTINUE,
        reason=Reason.UNVALIDATED_FIELD,
    ),
    Outcome.INVALID_EXPERIENCE: Rule(
        Next.REASK,
        "reask_experience",
        max_reasks=MAX_REASKS,
        on_exhausted=Next.MARK_AND_CONTINUE,
        reason=Reason.UNVALIDATED_FIELD,
    ),
    Outcome.INVALID_START_DATE: Rule(
        Next.REASK,
        "reask_start_date",
        max_reasks=MAX_REASKS,
        on_exhausted=Next.MARK_AND_CONTINUE,
        reason=Reason.UNVALIDATED_FIELD,
    ),
    Outcome.DATE_IN_PAST: Rule(
        Next.REASK,
        "reask_date_past",
        max_reasks=MAX_REASKS,
        on_exhausted=Next.MARK_AND_CONTINUE,
        reason=Reason.UNVALIDATED_FIELD,
    ),
}


def decide(outcome: Outcome, reasks_so_far: int) -> Next:
    """The step the code takes for `outcome`, given how often we already re-asked.

    Re-asking is the only step that depends on history: once the re-asks are used
    up, the rule's fallback applies instead. Every other step is the same no matter
    how many times the candidate has been asked.
    """
    rule = RULES[outcome]
    if rule.next is Next.REASK and reasks_so_far >= rule.max_reasks:
        assert rule.on_exhausted is not None  # guaranteed by test_outcomes
        return rule.on_exhausted
    return rule.next
