"""Stored figures as they are sent to anyone who may read them."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from apps.publications.api.schemas import Figure, FigureTable
from apps.publications.domain.figures import SUPPRESSED


def _figure(label: str, value: int | None) -> Figure:
    return Figure(label=label, value=value, text=SUPPRESSED if value is None else str(value))


def total_of(figures: Mapping[str, Any]) -> Figure:
    return _figure("Total", figures["total"])


def tables_of(figures: Mapping[str, Any]) -> list[FigureTable]:
    return [
        FigureTable(
            key=table["key"],
            title=table["title"],
            definition=table["definition"],
            cells=[_figure(cell["label"], cell["value"]) for cell in table["cells"]],
        )
        for table in figures["tables"]
    ]
