"""Structured output: schemas come from the Pydantic models that validate the same data."""

import json
from typing import Literal

import pytest
from pydantic import BaseModel, ValidationError

from sazon_screening.core.models import FIELD_ORDER, ConversationRecord, Field
from sazon_screening.core.ports import LoopReply
from sazon_screening.core.schemas import strict_json_schema
from sazon_screening.core.toolargs import (
    FlagArgs,
    ResolveArgs,
    SaveAnswerArgs,
    StagedReading,
    describe_invalid,
    dump_staged,
    load_staged,
)


class Inner(BaseModel):
    title: str  # a property that happens to be called "title" must survive
    note: str = "x"


class Outer(BaseModel):
    kind: Literal["a", "b"]
    inner: Inner
    items: list[Inner]
    maybe: int | None = None


def test_every_property_is_required_and_every_object_is_closed():
    schema = strict_json_schema(Outer)
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["kind", "inner", "items", "maybe"]  # defaults too: strict mode
    inner = schema["properties"]["inner"]
    assert inner["additionalProperties"] is False and inner["required"] == ["title", "note"]
    assert schema["properties"]["items"]["items"]["additionalProperties"] is False


def test_references_are_inlined_and_metadata_is_dropped():
    schema = strict_json_schema(Outer)
    assert "$defs" not in json.dumps(schema) and "$ref" not in json.dumps(schema)
    assert "title" in schema["properties"]["inner"]["properties"]  # the field, not metadata
    assert "title" not in schema["properties"]["inner"]  # the generated schema title is gone
    assert '"default"' not in json.dumps(schema)


def test_the_agents_final_reply_schema_is_what_the_old_hand_written_one_said():
    schema = strict_json_schema(LoopReply)
    assert set(schema["properties"]) == {"reply", "asks_field", "language"}
    assert schema["required"] == ["reply", "asks_field", "language"]
    assert schema["properties"]["language"]["enum"] == ["es", "en"]
    types = {t.get("type") for t in schema["properties"]["asks_field"]["anyOf"]}
    assert types == {"string", "null"} and schema["additionalProperties"] is False


def test_a_reply_that_matches_the_schema_validates_and_one_that_does_not_is_refused():
    ok = LoopReply.model_validate_json('{"reply":"hola","asks_field":null,"language":"es"}')
    assert ok.reply == "hola" and ok.asks_field is None
    for bad in ['{"reply":"x"}', '{"reply":"x","asks_field":null,"language":"fr"}', "nope"]:
        with pytest.raises(ValueError):
            LoopReply.model_validate_json(bad)


def test_save_answer_tool_schema_matches_its_argument_model():
    schema = strict_json_schema(SaveAnswerArgs)
    assert schema["required"] == ["field", "said", "value", "certainty", "ack", "reply_needed"]
    assert schema["properties"]["field"]["enum"] == [f.value for f in FIELD_ORDER]
    assert schema["properties"]["certainty"]["enum"] == ["clear", "unsure", "approximate"]
    kinds = [option.get("type") for option in schema["properties"]["value"]["anyOf"]]
    assert kinds == ["string", "integer", "array", "null"]
    assert "copied" in schema["properties"]["said"]["description"]


def test_the_one_round_arguments_are_offered_only_in_that_mode():
    from sazon_screening.core.loop import _save_schema  # pyright: ignore[reportPrivateUsage]

    default, one_round = _save_schema(False), _save_schema(True)
    assert default["required"] == ["field", "said", "value", "certainty"]
    assert set(default["properties"]) == {"field", "said", "value", "certainty"}
    assert "ack" in one_round["properties"] and "reply_needed" in one_round["properties"]


def test_the_other_two_tool_schemas():
    assert strict_json_schema(ResolveArgs)["properties"]["answer"]["enum"] == [
        "yes",
        "no",
        "unclear",
    ]
    assert strict_json_schema(FlagArgs)["required"] == ["reason"]


def test_a_conversation_record_schema_can_be_derived_too():
    # Not used by a vendor, but it proves the derivation copes with enums, nested models and unions.
    schema = strict_json_schema(ConversationRecord)
    assert schema["properties"]["state"]["enum"]


# --- tool arguments are parsed like any other model output -------------------------------------


def test_valid_arguments_parse():
    parsed = SaveAnswerArgs.model_validate(
        {"field": "city", "said": "vivo en Madrid", "value": "Madrid", "certainty": "clear"}
    )
    assert parsed.field is Field.CITY and parsed.value == "Madrid"
    assert (
        SaveAnswerArgs.model_validate({"field": "licence"}).certainty == "clear"
    )  # lenient defaults


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ({"field": "salary", "said": "x"}, "error: unknown field"),
        ({"said": "x"}, "error: unknown field"),  # no field at all
        ({"field": "city", "said": "x", "certainty": "sure"}, "invalid arguments (certainty)"),
        ({"field": "city", "said": "x", "value": {"a": 1}}, "invalid arguments (value"),
        ({"field": "city", "said": "x", "extra": 1}, "invalid arguments (extra)"),
        ({"field": "city", "said": 7}, "invalid arguments (said)"),
    ],
)
def test_malformed_arguments_get_an_error_the_model_can_read(args, message):
    with pytest.raises(ValidationError) as caught:
        SaveAnswerArgs.model_validate(args)
    assert message in describe_invalid(caught.value)


def test_the_readings_staged_for_confirmation_round_trip_and_old_rows_still_read():
    readings = [
        StagedReading(field=Field.CITY, value="Madrid", said="madrid o barcelona"),
        StagedReading(field=Field.EXPERIENCE_YEARS, value=2, said="dos"),
        StagedReading(field=Field.AVAILABILITY, value=["weekends"], said="findes"),
    ]
    assert load_staged(dump_staged(readings)) == readings
    # The format earlier versions stored in the database: a list of [field, value, said].
    old = '[["city", "Madrid", "madrid o barcelona"], ["experience_years", 2, "dos"]]'
    assert [(r.field, r.value, r.said) for r in load_staged(old)] == [
        (Field.CITY, "Madrid", "madrid o barcelona"),
        (Field.EXPERIENCE_YEARS, 2, "dos"),
    ]
