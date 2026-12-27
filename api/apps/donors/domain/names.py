"""Finds a person's name in a text, however the signs in it are written."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from itertools import groupby

_LETTERS = re.compile(r"[^\W\d_]+")
# Pieces of one name, as in Ng'ang'a or Ole-Sankale. The bound keeps a long text cheap to read.
_LONGEST_NAME = 5
# Shorter words, such as "a" or "to", make a name together with their neighbour too often by chance.
_SHORTEST_JOINED = 3


def _plain(text: str) -> str:
    """Without accents or capitals, which people leave out when they type a name."""
    signs = unicodedata.normalize("NFKD", text)
    # Lm holds letter-like apostrophes, which are no more part of a name than the ordinary one.
    return "".join(sign for sign in signs if unicodedata.category(sign) not in ("Mn", "Lm")).casefold()


def _parts(text: str) -> set[str]:
    """Each piece, and neighbouring pieces as one word: the signs or spaces between them are often left out."""
    return {run for run in _runs(_LETTERS.findall(_plain(text))) if len(run) > 1}


def _runs(pieces: Sequence[str]) -> set[str]:
    lengths = range(1, _LONGEST_NAME + 1)
    return {"".join(pieces[start : start + length]) for start in range(len(pieces)) for length in lengths}


def _long_neighbours(text: str) -> set[str]:
    """Neighbouring words as one, for a name that is recorded as one word and written as two."""
    found: set[str] = set()
    for are_long, words in groupby(_LETTERS.findall(_plain(text)), lambda word: len(word) >= _SHORTEST_JOINED):
        if are_long:
            found |= _runs(list(words))
    return found


def holds_part_of(text: str, names: Iterable[str], *, allowed: str = "") -> bool:
    """Whether ``text`` holds any part of ``names`` besides ``allowed``."""
    withheld = set().union(*map(_parts, names)) - _parts(allowed)
    # Short pieces are joined within one word only, so that "a man" never reads as a name.
    return any(not withheld.isdisjoint(said) for said in (*map(_parts, text.split()), _long_neighbours(text)))


def holds_code(text: str, codes: Iterable[str]) -> bool:
    said = _bare(text)
    return any(_bare(code) in said for code in codes)


def _bare(text: str) -> str:
    return "".join(sign for sign in _plain(text) if sign.isalnum())
