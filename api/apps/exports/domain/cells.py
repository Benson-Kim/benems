"""Turning values into text that is safe where it will be opened."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal

from apps.exports.domain.datasets import Cell

# Full-width forms are included because some spreadsheets read them as the ordinary character.
_STARTERS = "=+\\-@|%\uff1d\uff0b\uff0d\uff20"
# Spaces, controls and invisible characters are skipped by spreadsheets before they look for a formula.
_SKIPPED = r"[\s\x00-\x1f\x7f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]*"
_FORMULA = re.compile(f"{_SKIPPED}[{_STARTERS}]")
_FORMULA_AFTER_BREAK = re.compile(f"(\\r\\n|[\\r\\n])(?={_SKIPPED}[{_STARTERS}])")
_STRAY_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def neutralize(text: str) -> str:
    """Text a spreadsheet will show instead of running, marked with a leading apostrophe where needed."""
    cleaned = _FORMULA_AFTER_BREAK.sub(r"\1'", _STRAY_CONTROLS.sub("", text))
    return f"'{cleaned}" if _FORMULA.match(cleaned) or cleaned[:1] in ("\t", "\r", "\n") else cleaned


def plain(value: Cell) -> str:
    if value is None:
        return ""
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def csv_cell(value: Cell) -> str:
    """Only text is neutralized, so a number such as -5 stays a number."""
    return neutralize(value) if isinstance(value, str) else plain(value)


def without_missing_accents(text: str, available: frozenset[int]) -> tuple[str, bool]:
    """``text`` limited to the characters a font has: a letter loses its accent before it is replaced.

    The second value says whether anything changed.
    """
    shown = []
    for char in unicodedata.normalize("NFC", text):
        if ord(char) in available or char.isspace():
            shown.append(char)
            continue
        base = [part for part in unicodedata.normalize("NFKD", char) if not unicodedata.combining(part)]
        shown.append("".join(base) if base and all(ord(part) in available for part in base) else "?")
    result = "".join(shown)
    return result, result != unicodedata.normalize("NFC", text)


def pack(value: Cell) -> object:
    """A value as stored in a frozen row, keeping exact decimals apart from text."""
    if isinstance(value, Decimal):
        return {"decimal": str(value)}
    if isinstance(value, date):
        return value.isoformat()
    return value


def unpack(value: object) -> Cell:
    if isinstance(value, dict):
        return Decimal(str(value["decimal"]))
    if value is None or isinstance(value, str | int | float):
        return value
    raise ValueError("Not a stored cell.")
