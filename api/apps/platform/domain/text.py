"""Rules for text people type that other people later read."""

from __future__ import annotations

import re
import unicodedata

_ALLOWED_CONTROLS = frozenset("\t\n\r")
# Joins emoji sequences; every other format character (bidi overrides, zero-width spaces) can hide or
# reorder what a reader sees.
_ALLOWED_FORMAT = frozenset("\u200d")
# A path inside the web app: unreserved and sub-delimiter characters only, never "//" or "/\" after the
# first slash, which browsers read as a link to another site.
_APP_PATH = re.compile(r"/(?:[A-Za-z0-9\-._~%!$&'()*+,;=:@?#][A-Za-z0-9\-._~%!$&'()*+,;=:@/?#]*)?")


def has_hidden_characters(value: str) -> bool:
    """Control or invisible formatting characters that can disguise text shown to someone else."""
    for char in value:
        category = unicodedata.category(char)
        if category == "Cc" and char not in _ALLOWED_CONTROLS:
            return True
        if category == "Cf" and char not in _ALLOWED_FORMAT:
            return True
    return False


def is_app_path(value: str) -> bool:
    return _APP_PATH.fullmatch(value) is not None


def normalize_label(value: str) -> str:
    """One spelling per name, so look-alike names cannot sit side by side."""
    return " ".join(unicodedata.normalize("NFKC", value).split())
