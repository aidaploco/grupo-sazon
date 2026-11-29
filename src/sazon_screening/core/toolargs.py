"""The arguments of the agent's three tools, and the readings staged for confirmation, as
Pydantic models.

A tool call is model output, so it is parsed like any other: `build_tools` derives each tool's
JSON Schema from these models (what the vendor is told to produce), and the loop validates every
call against the same model (what the code accepts). A call that does not validate is answered with
an error the model can read and fix, never half-handled.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError, model_validator
from pydantic import Field as Described

from sazon_screening.core.models import Field

# What the model reads an answer as: text, a number of years, a list (availability), or nothing.
Reading = str | int | list[str] | None


class SaveAnswerArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: Field
    said: str = Described("", description="The few words (max six) that answer it, copied.")
    value: Reading = Described(
        None, description="Your reading of it, in the form the instructions give."
    )
    certainty: Literal["clear", "unsure", "approximate"] = "clear"
    # Only used when the system is set up to reply in one round; ignored (and never asked for)
    # otherwise.
    ack: str = Described(
        "", description="A short reaction to their answer, a few words, or empty. No question."
    )
    reply_needed: bool = Described(
        False,
        description=(
            "True when your reply must say more than a short reaction: they also asked you "
            "something, or you need to check something with them before moving on."
        ),
    )


class ResolveArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: Literal["yes", "no", "unclear"] = "unclear"


class FlagArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = ""


TOOL_ARGS: dict[str, type[BaseModel]] = {
    "save_answer": SaveAnswerArgs,
    "resolve_confirmation": ResolveArgs,
    "flag_for_recruiter": FlagArgs,
}


def describe_invalid(exc: ValidationError) -> str:
    """What the model is told when its arguments do not validate."""
    first = exc.errors()[0]
    place = ".".join(str(part) for part in first["loc"])
    if place == "field":
        return "error: unknown field"
    return f"error: invalid arguments ({place}): {first['msg']}"[:200]


class StagedReading(BaseModel):
    """A reading the model was unsure of, held back until the candidate confirms it."""

    field: Field
    value: Reading = None
    said: str = ""

    @model_validator(mode="before")
    @classmethod
    def _from_a_list(cls, data: Any) -> Any:
        # Stored by earlier versions as [field, value, said]; a conversation in flight still reads.
        if isinstance(data, (list, tuple)) and len(data) == 3:
            return {"field": data[0], "value": data[1], "said": data[2]}
        return data


_STAGED = TypeAdapter(list[StagedReading])


def dump_staged(readings: list[StagedReading]) -> str:
    return _STAGED.dump_json(readings).decode()


def load_staged(text: str) -> list[StagedReading]:
    return _STAGED.validate_json(text)
