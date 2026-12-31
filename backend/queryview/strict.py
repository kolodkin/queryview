"""The base of the models that read what a person or an agent writes: a query
entry, a param, a YAML document, a config file. A key the model does not
declare is refused, so a typo is named instead of silently dropped.

`refusal` words a failed validation as QueryView's messages do; a model's
typed fields are all non-empty strings, so one wording covers them."""

from __future__ import annotations

from typing import Annotated, Any, ClassVar

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationError


def _not_blank(value: str) -> str:
    if not value.strip():
        raise ValueError("blank")
    return value


# A string with something in it. No coercion: 1 is not "1".
Text = Annotated[str, Field(strict=True), AfterValidator(_not_blank)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # A key that was renamed, old -> new: refused as "old is now new".
    renamed: ClassVar[dict[str, str]] = {}


def refusal(model: type[Strict], data: dict[Any, Any]) -> str | None:
    """Why the mapping `data` is not a `model`, or None: a renamed key first,
    then an unknown one, then the first field of the wrong shape,
    then what the model's own validator raised."""
    try:
        model.model_validate(data)
    except ValidationError as e:
        errors = e.errors()
        unknown = [err["loc"][-1] for err in errors if err["type"] in ("extra_forbidden", "invalid_key")]
        for key in unknown:
            if key in model.renamed:
                return f"{key} is now {model.renamed[key]}"
        if unknown:
            return f"unknown key {unknown[0]!r}"
        first = errors[0]
        if not first["loc"]:
            return str(first.get("ctx", {}).get("error"))
        where = ".".join(str(part) for part in first["loc"])
        if first["type"] == "literal_error":
            return f"{where} must be {first.get('ctx', {}).get('expected')}"
        return f"{where} must be a {'map' if first['type'] == 'model_type' else 'non-empty string'}"
    return None
