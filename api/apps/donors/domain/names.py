"""Finds a person's name in a text, however the signs in it are written."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Iterator, Sequence

_LETTERS = re.compile(r"[^\W\d_]+")
# Pieces of one name, as in Ng'ang'a or Ole-Sankale. The bound keeps a long text cheap to read.
_LONGEST_NAME = 5
# Shorter words, such as "a" or "to", make a short name together with their neighbour too often by chance.
_SHORTEST_JOINED = 3
_LONG_NAME = 6


def _plain(text: str) -> str:
    """Without accents or capitals, which people leave out when they type a name."""
    signs = unicodedata.normalize("NFKD", text)
    # Lm holds letter-like apostrophes, which are no more part of a name than the ordinary one.
    return "".join(sign for sign in signs if unicodedata.category(sign) not in ("Mn", "Lm")).casefold()


def _parts(text: str) -> set[str]:
    """Each piece, and neighbouring pieces as one word: the signs or spaces between them are often left out."""
    return {name for name in map("".join, _runs(text)) if len(name) > 1}


def _runs(text: str) -> Iterator[Sequence[str]]:
    pieces = _LETTERS.findall(_plain(text))
    for start in range(len(pieces)):
        for length in range(1, _LONGEST_NAME + 1):
            yield pieces[start : start + length]


def _neighbours(text: str) -> set[str]:
    """Neighbouring words as one, for a name that is recorded as one word and written as several."""
    return {
        "".join(run)
        for run in _runs(text)
        if min(map(len, run)) >= _SHORTEST_JOINED or sum(map(len, run)) >= _LONG_NAME
    }


def holds_part_of(text: str, names: Iterable[str], *, allowed: str = "") -> bool:
    """Whether ``text`` holds any part of ``names`` besides ``allowed``."""
    withheld = set().union(*map(_parts, names)) - _parts(allowed)
    # Two short words never read as a short name, so "a man" is not Aman.
    return any(not withheld.isdisjoint(said) for said in (*map(_parts, text.split()), _neighbours(text)))


def holds_code(text: str, codes: Iterable[str]) -> bool:
    said = _bare(text)
    return any(_bare(code) in said for code in codes)


def _bare(text: str) -> str:
    return "".join(sign for sign in _plain(text) if sign.isalnum())
