from datetime import UTC, datetime
from uuid import uuid4

from sazon_screening.core.models import ConversationRecord, Field, FieldStatus, FieldValue
from sazon_screening.core.states import Reason, State
from sazon_screening.core.summary import build_summary


def _record(**overrides) -> ConversationRecord:
    def valid(value, raw="x", note=None):
        return FieldValue(value=value, status=FieldStatus.VALID, raw=raw, note=note)

    base = {
        "id": uuid4(),
        "candidate_id": uuid4(),
        "channel": "console",
        "market": "es",
        "state": State.QUALIFIED,
        "started_at": datetime(2026, 11, 24, tzinfo=UTC),
        "fields": {
            Field.NAME: valid("Ana Ruiz"),
            Field.LICENCE: valid(True),
            Field.CITY: valid("Madrid"),
            Field.AVAILABILITY: valid(["part_time", "weekends"]),
            Field.SCHEDULE: valid("evening"),
            Field.EXPERIENCE_YEARS: valid(0),
            Field.EXPERIENCE_PLATFORM: valid(None),
            Field.START_DATE: valid("2027-03-01", note="start date over 60 days out"),
        },
    }
    return ConversationRecord(**{**base, **overrides})


def test_summary_is_english_and_flags_the_notes():
    text = build_summary(_record()).text()
    assert "QUALIFIED" in text
    assert "Driver's licence: Yes" in text
    assert "Availability: Part-time, Weekends" in text
    assert "Preferred schedule: Evening" in text
    assert "Platform: None" in text
    assert "Start date: 2027-03-01" in text
    assert "- Start date: start date over 60 days out" in text


def test_unvalidated_and_missing_fields_are_open_points():
    record = _record(
        state=State.NEEDS_REVIEW, outcome_reason=Reason.UNVALIDATED_FIELD, flagged=True
    )
    record.fields[Field.SCHEDULE] = FieldValue(
        value=None, status=FieldStatus.NEEDS_REVIEW, raw="cuando sea"
    )
    del record.fields[Field.CITY]
    summary = build_summary(record)
    assert summary.reason == "unvalidated_field"
    assert 'Preferred schedule could not be validated: "cuando sea"' in summary.open_points
    assert "City was not collected" in summary.open_points
    assert "Conversation was flagged for a human to read" in summary.open_points
    assert "NEEDS REVIEW (unvalidated field)" in summary.text()


def _flag(summary) -> list[str]:
    return [p for p in summary.open_points if p.startswith("Platform was recorded as none")]


def test_a_platform_skipped_at_zero_years_is_flagged_once_the_years_are_corrected():
    skipped = FieldValue(value=None, status=FieldStatus.VALID, raw="")  # what the agent stores
    record = _record()
    assert _flag(build_summary(record)) == []  # 0 years, no platform: nothing odd
    record.fields[Field.EXPERIENCE_PLATFORM] = skipped
    record.fields[Field.EXPERIENCE_YEARS] = FieldValue(value=2, status=FieldStatus.VALID, raw="2")
    (point,) = _flag(build_summary(record))
    assert "now 2 years" in point


def test_a_platform_the_candidate_said_they_have_none_of_is_not_flagged():
    record = _record()
    record.fields[Field.EXPERIENCE_YEARS] = FieldValue(value=3, status=FieldStatus.VALID, raw="3")
    record.fields[Field.EXPERIENCE_PLATFORM] = FieldValue(
        value=None, status=FieldStatus.VALID, raw="ninguna"
    )
    assert _flag(build_summary(record)) == []


def test_an_answer_a_recruiter_changed_is_marked_and_the_others_are_not():
    record = _record()
    record.fields[Field.CITY] = FieldValue(
        value="Sevilla", status=FieldStatus.VALID, raw="Sevilla", edited_by="recruiter"
    )
    fields = build_summary(record).fields
    assert fields["City"] == "Sevilla (edited by recruiter)"
    assert all("edited" not in v for k, v in fields.items() if k != "City")
