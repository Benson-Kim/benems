"""The operations pack: one table of what the people who run a mission trip need on paper.

A row is made only from the fields named here, so nothing else that a record holds can end up in a pack."""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterable
from dataclasses import astuple, dataclass, fields


@dataclass(frozen=True, slots=True)
class PackRow:
    section: str
    item: str
    date: str = ""
    start: str = ""
    end: str = ""
    place: str = ""
    person: str = ""
    quantity: str = ""
    state: str = ""


HEADINGS = tuple(field.name.capitalize() for field in fields(PackRow))


def to_csv(rows: Iterable[PackRow], cell: Callable[[str], str]) -> bytes:
    """``cell`` makes text safe to open in a spreadsheet. The mark at the start tells programs it is UTF-8."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(HEADINGS)
    for row in rows:
        writer.writerow([cell(value) for value in astuple(row)])
    return b"\xef\xbb\xbf" + output.getvalue().encode("utf-8")
