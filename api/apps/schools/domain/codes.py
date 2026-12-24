"""One spelling for the codes and names that identify a record."""

from __future__ import annotations

import re

from apps.platform.domain.errors import ValidationError
from apps.platform.domain.text import has_hidden_characters, normalize_label

_CODE = re.compile(r"[A-Z0-9](?:[A-Z0-9/-]{0,30}[A-Z0-9])?")


def normalize_code(value: str) -> str:
    code = normalize_label(value).upper()
    if not _CODE.fullmatch(code):
        raise ValidationError("A code has up to 32 letters, digits, hyphens or slashes.")
    return code


def clean_name(value: str) -> str:
    name = normalize_label(value)
    if not name:
        raise ValidationError("A name is required.")
    if has_hidden_characters(name):
        raise ValidationError("Text must not contain control or invisible formatting characters.")
    return name
