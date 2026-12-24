"""Draws an export as a PDF from plain text. No page is ever loaded or run."""

from __future__ import annotations

import io
import re
from collections.abc import Sequence
from functools import lru_cache
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

from apps.exports.domain.cells import without_missing_accents

MAX_CELL_LENGTH = 1_000
# The time a cell takes grows with the square of its lines once it is taller than a page.
MAX_CELL_LINES = 30
MAX_LABEL_LENGTH = 100
_FONT = "Vera"
_BOLD = "VeraBd"
_ACCENT_NOTE = "Some accents and symbols cannot be drawn here. The CSV and JSON formats keep the exact spelling."
_CUT_NOTE = "Text ending in [...] was too long for this page. The CSV and JSON formats keep all of it."
# Longer than any word, such as an address or a code, and wider than a narrow column.
_UNBROKEN = re.compile(r"\S{40}")
_BLANK_LINES = re.compile(r"\n\s*\n")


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
        self.cut = False

    def __call__(self, text: str, style: ParagraphStyle, longest: int = MAX_CELL_LENGTH) -> Paragraph:
        shown, changed = without_missing_accents(text[:longest], self._available)
        self.changed = self.changed or changed
        lines = _BLANK_LINES.sub("\n\n", shown).split("\n")
        shown = "\n".join(lines[:MAX_CELL_LINES])
        if len(text) > longest or len(lines) > MAX_CELL_LINES:
            shown = f"{shown} [...]"
            self.cut = True
        if _UNBROKEN.search(shown):
            style = ParagraphStyle(f"{style.name}-anywhere", parent=style, wordWrap="CJK")
        return Paragraph(escape(shown).replace("\n", "<br/>"), style)


def draw(title: str, subtitle: str, header: Sequence[str], rows: Sequence[Sequence[str]]) -> bytes:
    text = _Text()
    heading = ParagraphStyle("title", fontName=_BOLD, fontSize=13, leading=17)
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
        title=title,
        author="",
        invariant=1,
    )
    table = LongTable(
        [
            [text(label, head, MAX_LABEL_LENGTH) for label in header],
            *([text(value, cell) for value in row] for row in rows),
        ],
        colWidths=[document.width / len(header)] * len(header),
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
    story = [text(title, heading), text(subtitle, small, 2 * MAX_CELL_LENGTH), Spacer(1, 4 * mm), table]
    for needed, note in ((text.changed, _ACCENT_NOTE), (text.cut, _CUT_NOTE)):
        if needed:
            story += [Spacer(1, 3 * mm), text(note, small)]
    document.build(story)
    return out.getvalue()
