"""Turning values into text that is safe where it will be opened."""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from decimal import Decimal

from apps.exports.domain.datasets import Cell

# Full-width forms are included because some spreadsheets read them as the ordinary character.
_STARTERS = "=+\\-@|%\uff1d\uff0b\uff0d\uff20\uff5c\uff05"
# Spaces, controls and invisible characters are skipped by spreadsheets before they look for a formula.
_SKIPPED = r"[\s\x00-\x1f\x7f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]*"
_FORMULA = re.compile(f"{_SKIPPED}[{_STARTERS}]")
_FORMULA_AFTER_BREAK = re.compile(f"(\\r\\n|[\\r\\n])(?={_SKIPPED}[{_STARTERS}])")
_STRAY_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_LINE_BREAKS = re.compile(r"\r\n?|[\x0b\x0c\x85\u2028\u2029]")
_SEPARATORS = re.compile(r"[\x1c-\x1f]")
# What XML 1.0 leaves out, and the PDF writer reads its text as XML.
_NOT_XML = re.compile(r"[\x00-\x08\x0e-\x1b\x7f-\x9f\ud800-\udfff\ufffe\uffff]")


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
    """``text`` limited to line breaks, tabs, spaces and the characters a font has: a letter loses its accent
    before it is replaced.

    The second value says whether anything changed.
    """
    spaced = _SEPARATORS.sub(" ", _LINE_BREAKS.sub("\n", text))
    wanted = unicodedata.normalize("NFC", _NOT_XML.sub("", spaced))
    shown = []
    for char in wanted:
        if char in "\n\t " or ord(char) in available:
            shown.append(char)
            continue
        base = [part for part in unicodedata.normalize("NFKD", char) if not unicodedata.combining(part)]
        shown.append("".join(base) if base and all(ord(part) in available for part in base) else "?")
    result = "".join(shown)
    return result, result != wanted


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
