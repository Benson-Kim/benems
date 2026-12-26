"""Rules for the text a survey shows and the text people answer with."""

from __future__ import annotations

import re
import unicodedata

from apps.platform.domain.errors import ValidationError
from apps.platform.domain.text import has_hidden_characters, starts_like_formula

_LINE_BREAKS = re.compile(r"[\n\r\v\f\x85]")
_REMOVED = "[removed]"
# What most often names someone in free text. A name itself cannot be recognised, which the interface says.
_IDENTIFYING = re.compile(
    r"""
    [^\s@]+@[^\s@]+\.[^\s@]+            # an email address
    | (?:https?://|www\.)\S+            # a link
    | (?<!\w)@\w{2,}                    # an account name
    | \b[A-Z]{2,5}-?\d{3,}\b            # a record code
    | \+?\d[\d\s().-]{5,}\d             # a phone, identity or account number
    """,
    re.VERBOSE,
)


def _normalized(value: str) -> str:
    text = unicodedata.normalize("NFC", value).strip()
    if has_hidden_characters(text):
        raise ValidationError("Text must not contain control or invisible formatting characters.")
    return text


def clean_label(value: str, *, what: str, longest: int, lines: bool = False, required: bool = True) -> str:
    """Text a survey's author wrote, which others read on screen and in a spreadsheet."""
    text = _normalized(value)
    if required and not text:
        raise ValidationError(f"{what} is required.")
    if len(text) > longest:
        raise ValidationError(f"{what} has at most {longest} characters.")
    if not lines and _LINE_BREAKS.search(text):
        raise ValidationError(f"{what} must be a single line.")
    if any(starts_like_formula(line) for line in text.splitlines()):
        raise ValidationError(f"{what} must not start with a character a spreadsheet reads as a formula.")
    return text


def clean_answer(value: str, *, longest: int, lines: bool) -> str:
    """Text someone answered with. It may start in any way, since exports make it safe."""
    text = _normalized(value)
    if len(text) > longest:
        raise ValidationError(f"Keep this answer to {longest} characters.")
    if not lines and _LINE_BREAKS.search(text):
        raise ValidationError("Keep this answer to a single line.")
    return text


def scrub(text: str) -> str:
    """``text`` without the contact details, links and codes that would tell who wrote it."""
    return _IDENTIFYING.sub(_REMOVED, text)
