"""Figures for one donor, protected against everything anyone else was ever shown.

Two donors may be one household, and any donor can read the public figures. So a snapshot is compared with every
earlier one of every donor and with every public one, whether or not it was published: a draft was read by whoever
prepared it. The comparison is the one public figures go through, and nothing here decides what is safe.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from apps.publications.domain.figures import (
    Breakdown,
    Cohort,
    EarlierFigures,
    PublicFigures,
    build_figures,
    shown_sets,
)

DEFINITION_VERSION = "donor-impact-1"
NOT_RECORDED = "Not recorded"
# Each person's groups come in this order.
BREAKDOWNS = (
    Breakdown("stage", "Stage", "Where each person was in the programme when these figures were prepared."),
    Breakdown("county", "Home county", "The county each person comes from, where it is recorded."),
)


@dataclass(frozen=True, slots=True)
class ProtectedFigures:
    figures: PublicFigures
    # The people behind each figure that is shown, which later figures are compared with.
    shown: tuple[frozenset[str], ...]


def protect(cohort: Cohort, earlier: Sequence[EarlierFigures]) -> ProtectedFigures:
    figures = build_figures(cohort, BREAKDOWNS, earlier)
    return ProtectedFigures(figures, shown_sets(cohort, figures))
