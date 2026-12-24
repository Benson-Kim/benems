"""Writes the frozen rows as CSV, JSON or PDF. The PDF is drawn directly; no page is ever loaded or run."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from apps.exports.domain.cells import csv_cell, plain, without_missing_accents
from apps.exports.domain.datasets import Cell
from apps.exports.models import ExportFormat

_FONT = "Vera"
_BOLD = "VeraBd"
_ACCENT_NOTE = "Some accents and symbols cannot be drawn here. The CSV and JSON formats keep the exact spelling."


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


@lru_cache(maxsize=1)
def _drawable() -> frozenset[int]:
    """Registers the fonts and returns the characters both of them can draw."""
    fonts = [TTFont(name, f"{name}.ttf") for name in (_FONT, _BOLD)]
    for font in fonts:
        pdfmetrics.registerFont(font)
    return frozenset(fonts[0].face.charToGlyph) & frozenset(fonts[1].face.charToGlyph)


class _Text:
    """Makes paragraphs from plain text. A paragraph understands markup, including images fetched from an
    address, so every value is escaped before it becomes one."""

    def __init__(self) -> None:
        self._available = _drawable()
        self.changed = False

    def __call__(self, text: str, style: ParagraphStyle) -> Paragraph:
        shown, changed = without_missing_accents(text, self._available)
        self.changed = self.changed or changed
        return Paragraph(escape(shown).replace("\n", "<br/>"), style)


def _pdf(sheet: Sheet) -> bytes:
    text = _Text()
    title = ParagraphStyle("title", fontName=_BOLD, fontSize=13, leading=17)
    small = ParagraphStyle("small", fontName=_FONT, fontSize=8, leading=11, textColor=colors.HexColor("#555555"))
    head = ParagraphStyle("head", fontName=_BOLD, fontSize=7.5, leading=10)
    cell = ParagraphStyle("cell", fontName=_FONT, fontSize=7.5, leading=10)
    out = io.BytesIO()
    document = SimpleDocTemplate(
        out,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=sheet.title,
        author="",
        invariant=1,
    )
    body = [[text(plain(value), cell) for value in row] for row in sheet.rows]
    table = LongTable(
        [[text(label, head) for label in sheet.header], *body],
        colWidths=[document.width / len(sheet.header)] * len(sheet.header),
        repeatRows=1,
        splitInRow=1,
    )
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c8c8c8")),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#efefef")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story = [text(sheet.title, title), text(sheet.subtitle, small), Spacer(1, 4 * mm), table]
    if text.changed:
        story += [Spacer(1, 3 * mm), text(_ACCENT_NOTE, small)]
    document.build(story)
    return out.getvalue()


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
