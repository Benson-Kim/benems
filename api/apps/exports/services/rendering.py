"""Writes the frozen rows as CSV, JSON or PDF. The PDF is drawn in a process of its own, with its own limits."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from apps.exports.domain.cells import csv_cell, plain
from apps.exports.domain.datasets import Cell
from apps.exports.models import ExportFormat
from apps.filestore.limited_process import run_limited

PDF_TIMEOUT_SECONDS = 180


@dataclass(frozen=True, slots=True)
class Sheet:
    title: str
    subtitle: str
    header: Sequence[str]
    rows: Sequence[Sequence[Cell]]


def _csv(sheet: Sheet) -> bytes:
    out = io.StringIO(newline="")
    # Quoting every cell keeps a semicolon inside one from starting a new cell where semicolons separate them.
    writer = csv.writer(out, lineterminator="\r\n", quoting=csv.QUOTE_ALL)
    writer.writerow([csv_cell(label) for label in sheet.header])
    writer.writerows([csv_cell(value) for value in row] for row in sheet.rows)
    # The byte order mark tells spreadsheets the text is UTF-8, so names keep their accents.
    return out.getvalue().encode("utf-8-sig")


def _json_value(value: Cell) -> object:
    if isinstance(value, Decimal):
        return str(value)
    return plain(value) if value is not None and not isinstance(value, str | int | float) else value


def _json(sheet: Sheet) -> bytes:
    records = [
        {label: _json_value(value) for label, value in zip(sheet.header, row, strict=True)} for row in sheet.rows
    ]
    return json.dumps(records, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")


def _pdf(sheet: Sheet) -> bytes:
    page = {
        "title": sheet.title,
        "subtitle": sheet.subtitle,
        "header": list(sheet.header),
        "rows": [[plain(value) for value in row] for row in sheet.rows],
    }
    return run_limited(
        "apps.exports.services.pdf_process", data=json.dumps(page).encode("ascii"), timeout=PDF_TIMEOUT_SECONDS
    )


@dataclass(frozen=True, slots=True)
class FormatRule:
    mime: str
    extension: str
    write: Callable[[Sheet], bytes]


FORMATS = {
    ExportFormat.CSV: FormatRule("text/csv", ".csv", _csv),
    ExportFormat.JSON: FormatRule("application/json", ".json", _json),
    ExportFormat.PDF: FormatRule("application/pdf", ".pdf", _pdf),
}


def subtitle(purpose: str, requested_at: datetime, rows: int) -> str:
    return f"{rows} rows, taken {requested_at:%d %b %Y %H:%M} UTC. Purpose: {purpose}"
