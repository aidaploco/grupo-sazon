"""The recruiter summary, built by code from stored fields. The model never writes it.

Why code: a summary a recruiter acts on must match what was validated and stored.
A model-written summary could round a number, smooth over an unvalidated answer or
quietly drop the open point, and nobody would see it.
"""

from pydantic import BaseModel

from sazon_screening.core.models import (
    FIELD_ORDER,
    ConversationRecord,
    Field,
    FieldStatus,
    FieldValue,
)
from sazon_screening.core.states import State


class Summary(BaseModel):
    state: State
    reason: str | None
    language: str
    fields: dict[str, str]
    open_points: list[str]
    flagged: bool

    def text(self) -> str:
        head = self.state.value.replace("_", " ").upper()
        if self.reason:
            head += f" ({self.reason.replace('_', ' ')})"
        rows = [f"{label}: {value}" for label, value in self.fields.items()]
        points = [f"- {p}" for p in self.open_points] or ["- none"]
        return "\n".join([head, *rows, "Open points:", *points])


_LABELS = {
    Field.NAME: "Name",
    Field.LICENCE: "Driver's licence",
    Field.CITY: "City",
    Field.AVAILABILITY: "Availability",
    Field.SCHEDULE: "Preferred schedule",
    Field.EXPERIENCE_YEARS: "Delivery experience (years)",
    Field.EXPERIENCE_PLATFORM: "Platform",
    Field.START_DATE: "Start date",
}


_AVAILABILITY = {"full_time": "Full-time", "part_time": "Part-time", "weekends": "Weekends"}


def _show(field: Field, item: FieldValue) -> str:
    """Recruiter-facing text: English labels and values, whatever language the chat was in."""
    shown = _show_value(field, item)
    return f"{shown} (edited by recruiter)" if item.edited_by else shown


def _show_value(field: Field, item: FieldValue) -> str:
    value = item.value
    if item.status is FieldStatus.NEEDS_REVIEW:
        return f'"{item.raw}" (unvalidated)'
    if field is Field.LICENCE:
        return "Yes" if value else "No"
    if field is Field.AVAILABILITY and isinstance(value, list):
        return ", ".join(_AVAILABILITY.get(str(v), str(v)) for v in value)
    if field is Field.SCHEDULE:
        return str(value).capitalize()
    if field is Field.EXPERIENCE_PLATFORM and value is None:
        return "None"
    return str(value)


def build_summary(record: ConversationRecord) -> Summary:
    fields: dict[str, str] = {}
    open_points: list[str] = []
    for field in (Field.NAME, *[f for f in FIELD_ORDER if f is not Field.NAME]):
        item = record.fields.get(field)
        if item is None:
            open_points.append(f"{_LABELS[field]} was not collected")
            continue
        fields[_LABELS[field]] = _show(field, item)
        if item.status is FieldStatus.NEEDS_REVIEW:
            open_points.append(f'{_LABELS[field]} could not be validated: "{item.raw}"')
        elif item.note:
            open_points.append(f"{_LABELS[field]}: {item.note}")
    years, platform = (
        record.fields.get(Field.EXPERIENCE_YEARS),
        record.fields.get(Field.EXPERIENCE_PLATFORM),
    )
    if (
        years is not None
        and isinstance(years.value, int)
        and years.value > 0
        and platform is not None
        and platform.value is None
        and not platform.raw
    ):
        # The platform was never asked: it was filled in as "none" when the experience was 0 years.
        open_points.append(
            f"Platform was recorded as none when experience was 0, but experience is now "
            f"{years.value} years: check the platform"
        )
    open_points.extend(record.notes)
    if record.flagged:
        open_points.append("Conversation was flagged for a human to read")
    return Summary(
        state=record.state,
        reason=record.outcome_reason.value if record.outcome_reason else None,
        language=record.language,
        fields=fields,
        open_points=open_points,
        flagged=record.flagged,
    )
