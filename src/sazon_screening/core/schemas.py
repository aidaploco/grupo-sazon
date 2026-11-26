"""JSON Schemas for structured model output, derived from Pydantic models.

The vendors' structured outputs take a JSON Schema in a strict form: every property required, no
extra properties, no references. Writing those schemas by hand next to the Pydantic model that
validates the same data means two descriptions of one thing, and the day one changes without the
other the model is told to produce something the code rejects. This derives the schema from the
model, so there is only one.
"""

from typing import Any

from pydantic import BaseModel

# Metadata the vendors do not need; `default` goes because strict mode requires every property.
_DROPPED = {"title", "default"}


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """The model's JSON Schema: references inlined, every object closed, every property required."""
    raw = model.model_json_schema()
    definitions = raw.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            target = definitions[node["$ref"].rsplit("/", 1)[-1]]
            siblings = {k: v for k, v in node.items() if k != "$ref"}
            return walk({**target, **siblings})
        out: dict[str, Any] = {}
        for key, value in node.items():
            if key in _DROPPED:
                continue
            if key == "properties":  # property names are not keywords: "title" may be a field
                out[key] = {name: walk(sub) for name, sub in value.items()}
            else:
                out[key] = walk(value)
        if "properties" in out:
            out["additionalProperties"] = False
            out["required"] = list(out["properties"])
        return out

    return walk(raw)
