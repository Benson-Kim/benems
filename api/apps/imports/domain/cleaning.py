"""Making text cells safe to store and to open in a spreadsheet later."""

from __future__ import annotations

import unicodedata

# A cell starting with one of these runs as a formula in spreadsheet programs, which also accept the
# full-width forms.
_FORMULA_STARTS = "=+-@\uff1d\uff0b\uff0d\uff20"
_JOINER = "\u200d"


def _visible(char: str) -> str:
    if char in "\t\r\n":
        return " "
    return "" if unicodedata.category(char) in {"Cc", "Cf"} and char != _JOINER else char


def clean_text(value: str) -> str:
    text = "".join(_visible(char) for char in unicodedata.normalize("NFC", value))
    return " ".join(text.split()).lstrip(_FORMULA_STARTS + " " + _JOINER)


def has_hidden_characters(value: str) -> bool:
    """Control characters, and the marks that reverse the direction of text or take no space at all."""
    return any(unicodedata.category(char) in {"Cc", "Cf"} for char in value)
