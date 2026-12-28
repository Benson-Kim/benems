"""Figures for one donor, protected against everything anyone else was ever shown.

Two donors may be one household, and any donor can read the public figures. So a snapshot is compared with every
earlier one of every donor and with every public one, whether or not it was published: a draft was read by whoever
prepared it. The comparison is the one public figures go through, and nothing here decides what is safe.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from apps.publications.domain.figures import (
    Breakdown,
    Cohort,
    EarlierFigures,
    PublicCell,
    PublicFigures,
    PublicTable,
    build_figures,
    shown_sets,
)

DEFINITION_VERSION = "donor-impact-1"
# Each person's groups come in this order.
BREAKDOWNS = (
    Breakdown("stage", "Stage", "Where each person was in the programme when these figures were prepared."),
    Breakdown("county", "Home county", "The county each person comes from, where it is recorded."),
)
_HIDDEN_ROWS = {"stage": "Other stages (hidden)", "county": "Other counties (hidden)"}


@dataclass(frozen=True, slots=True)
class ProtectedFigures:
    figures: PublicFigures
    # The people behind each figure that is shown, which later figures are compared with.
    shown: tuple[frozenset[str], ...]


def _without_hidden_labels(table: PublicTable) -> PublicTable:
    """That a group exists says something about the few people in it, so hidden groups share one row."""
    shown = tuple(cell for cell in table.cells if cell.value is not None)
    if len(shown) == len(table.cells):
        return table
    return replace(table, cells=(*shown, PublicCell(_HIDDEN_ROWS[table.key], None)))


def protect(cohort: Cohort, earlier: Sequence[EarlierFigures]) -> ProtectedFigures:
    figures = build_figures(cohort, BREAKDOWNS, earlier)
    unnamed = replace(figures, tables=tuple(map(_without_hidden_labels, figures.tables)))
    return ProtectedFigures(unnamed, shown_sets(cohort, figures))
