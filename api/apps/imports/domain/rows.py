"""The shape of each kind of imported row, and how a raw row becomes one."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints
from pydantic import ValidationError as SchemaValidationError

from apps.imports.domain.cleaning import clean_text, has_hidden_characters

Cell = str | int | float | bool | None


@dataclass(frozen=True, slots=True)
class TextCell:
    """Marks a free-text column. Other columns have a strict format of their own, so cleaning them
    could only turn a wrong value into a wrong one that passes."""


MAX_KEY_LENGTH = 128
_KEY = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 ._/-]*[A-Za-z0-9])?")
SourceKey = Annotated[str, StringConstraints(max_length=MAX_KEY_LENGTH, pattern=f"^{_KEY.pattern}$")]
Label = Annotated[str, TextCell(), StringConstraints(min_length=1, max_length=150)]
OptionalLabel = Annotated[str, TextCell(), StringConstraints(max_length=150)]
Phone = Annotated[str, StringConstraints(pattern=r"^\+?[0-9]{7,15}$")]


class ImportedRow(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    source_key: SourceKey


class SchoolRow(ImportedRow):
    name: Label
    county: Label
    category: Literal["National", "Extra-County", "County", "Sub-County"]
    type: OptionalLabel = ""


class BeneficiaryRow(ImportedRow):
    full_name: Label
    stage: Literal["Secondary student", "College student", "Graduate"]
    county: OptionalLabel = ""
    level: OptionalLabel = ""
    school_key: SourceKey | None = None
    date_of_birth: date | None = None
    guardian_phone: Phone | None = None


@dataclass(frozen=True, slots=True)
class CleanedRow:
    source_key: str
    values: dict[str, Cell]
    cleaned_fields: list[str]


def _is_text(schema: type[ImportedRow], name: str) -> bool:
    field = schema.model_fields.get(name)
    # An unknown column is refused later, but it is stored and shown in the preview until then.
    return field is None or any(isinstance(item, TextCell) for item in field.metadata)


def clean_row(schema: type[ImportedRow], raw: Mapping[str, Cell]) -> CleanedRow:
    values: dict[str, Cell] = {}
    changed = []
    for name, value in raw.items():
        cleaned = clean_text(value) if isinstance(value, str) and _is_text(schema, name) else value
        values[name] = cleaned
        if cleaned != value:
            changed.append(name)
    return CleanedRow(_shown_key(raw.get("source_key")), values, sorted(changed))


def _shown_key(key: Cell) -> str:
    """A key that is not valid is refused in the preview, but it is stored and shown until then."""
    if not isinstance(key, str):
        return ""
    return (key if _KEY.fullmatch(key) else clean_text(key))[:MAX_KEY_LENGTH]


def hidden_in(schema: type[ImportedRow], raw: Mapping[str, Cell]) -> str | None:
    """The first column whose name, or whose value in a strict format, hides characters. Free text is cleaned."""
    for name, value in raw.items():
        if has_hidden_characters(name):
            return clean_text(name)
        if isinstance(value, str) and not _is_text(schema, name) and has_hidden_characters(value):
            return name
    return None


def parse_row(schema: type[ImportedRow], values: Mapping[str, Any]) -> tuple[ImportedRow | None, list[dict[str, str]]]:
    """Validate as JSON, so a date is accepted as text but a number is never accepted as a name."""
    try:
        return schema.model_validate_json(json.dumps(values)), []
    except SchemaValidationError as exc:
        return None, [
            {"field": ".".join(str(part) for part in error["loc"])[:64] or "row", "message": error["msg"]}
            for error in exc.errors(include_url=False, include_input=False, include_context=False)
        ]
