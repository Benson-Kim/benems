"""Rules for text people type that other people later read."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import unquote

_ALLOWED_CONTROLS = frozenset("\t\n\r")
# Format characters (bidi overrides, zero-width spaces) can hide or reorder what a reader sees; surrogates,
# private-use characters and line or paragraph separators display differently from one device to the next.
_HIDDEN_CATEGORIES = frozenset({"Cf", "Cs", "Co", "Zl", "Zp"})
# Letters and symbols that display as nothing.
_BLANK_LOOKALIKES = frozenset("\u115f\u1160\u2800\u3164\uffa0")
_JOINER = "\u200d"
_EMOJI_CATEGORIES = frozenset({"So", "Sk", "Mn"})
_PATH_CHARACTERS = re.compile(r"/[A-Za-z0-9\-._~%!$&'()*+,;=:@/?#]*")
_BROKEN_ESCAPE = re.compile(r"%(?![0-9A-Fa-f]{2})")
# What makes a spreadsheet read text as a formula. Full-width forms are included because some read them as the
# ordinary character.
FORMULA_STARTERS = "=+\\-@|%\uff1d\uff0b\uff0d\uff20\uff5c\uff05"
# Spaces, controls and invisible characters are skipped by spreadsheets before they look for a formula.
SKIPPED_BEFORE_FORMULA = r"[\s\x00-\x1f\x7f\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]*"
_FORMULA = re.compile(f"{SKIPPED_BEFORE_FORMULA}[{FORMULA_STARTERS}]")


def _joins_emoji(value: str, index: int) -> bool:
    before, after = value[index - 1 : index], value[index + 1 : index + 2]
    return (
        bool(before and after)
        and unicodedata.category(before) in _EMOJI_CATEGORIES
        and unicodedata.category(after) in _EMOJI_CATEGORIES
    )


def has_hidden_characters(value: str) -> bool:
    """Control or invisible formatting characters that can disguise text shown to someone else."""
    for index, char in enumerate(value):
        category = unicodedata.category(char)
        if category == "Cc" and char not in _ALLOWED_CONTROLS:
            return True
        if char in _BLANK_LOOKALIKES:
            return True
        if category in _HIDDEN_CATEGORIES and not (char == _JOINER and _joins_emoji(value, index)):
            return True
    return False


def starts_like_formula(value: str) -> bool:
    """A spreadsheet would run this text instead of showing it."""
    return _FORMULA.match(value) is not None


def is_app_path(value: str) -> bool:
    """A page path inside the web app that no browser can read as a link to another site.

    Judged as written and once decoded, since a browser or router may decode it: no "//" or backslash, no
    "." or ".." segment, no control character, and no escape that decodes to a further escape.
    """
    if _PATH_CHARACTERS.fullmatch(value) is None or _BROKEN_ESCAPE.search(value):
        return False
    path = unquote(re.split(r"[?#]", value, maxsplit=1)[0])
    if "%" in path or "//" in path or "\\" in path or {".", ".."} & set(path.split("/")):
        return False
    return not any(unicodedata.category(char) == "Cc" or char == "\ufffd" for char in unquote(value))


def normalize_label(value: str) -> str:
    """One spelling per name, so look-alike names cannot sit side by side."""
    return " ".join(unicodedata.normalize("NFKC", value).split())


def fold_label(value: str) -> str:
    """The key two spellings of one name share. Stored beside the name rather than computed by the database,
    whose lower-casing depends on its locale and never folds letters such as the German sharp s."""
    return normalize_label(normalize_label(value).casefold())
