"""Turns a group of people into public tables in which nobody can be picked out.

A cell under five is hidden. Hiding one cell is never enough, because the rest and the total give it away, so
more are hidden until the hidden ones could be split in several ways. Then every combination with everything
published before is tested, and figures are hidden until no combination rests on fewer than five people.
Everything hidden carries the same label, whatever the reason.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from apps.publications.domain.disclosure import Effort, TooComplexError, known_sums, revealing_combination

THRESHOLD = 5
SUPPRESSED = "Suppressed"
_SMALLEST_HIDDEN_SUM = 2 * THRESHOLD
# How many different values a small hidden cell must still be able to take, for someone who knows the rules.
_POSSIBLE_VALUES = 3

Cohort = Mapping[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class Breakdown:
    key: str
    title: str
    definition: str


@dataclass(frozen=True, slots=True)
class PublicCell:
    label: str
    value: int | None


@dataclass(frozen=True, slots=True)
class PublicTable:
    key: str
    title: str
    definition: str
    cells: tuple[PublicCell, ...]


@dataclass(frozen=True, slots=True)
class PublicFigures:
    total: int | None
    tables: tuple[PublicTable, ...]


@dataclass(frozen=True, slots=True)
class EarlierFigures:
    """What an earlier snapshot showed: everyone it covered, and the people behind each figure it published.

    A figure lists someone as often as it counted them. ``counted_again`` is how many records of people already
    covered the snapshot counted besides, because nobody knew yet that they were one person."""

    cohort: frozenset[str]
    shown: tuple[tuple[str, ...], ...]
    counted_again: int = 0


@dataclass(slots=True)
class _Table:
    cells: dict[str, frozenset[str]]
    hidden: set[str] = field(default_factory=set)

    def shown(self) -> list[str]:
        """Labels still shown, smallest cell first, in an order that does not depend on the input."""
        return sorted(self.cells.keys() - self.hidden, key=lambda label: (len(self.cells[label]), label))

    def _is_ambiguous(self) -> bool:
        """Whether the hidden cells, whose sum can be worked out, could still be split in several ways."""
        sizes = [len(self.cells[label]) for label in self.hidden]
        small = [size for size in sizes if size < THRESHOLD]
        large = len(sizes) - len(small)
        total = sum(sizes)
        if len(sizes) < 2 or large < 1 or total < _SMALLEST_HIDDEN_SUM:
            return False
        if not small:
            return True
        shown = self.shown()
        # A cell hidden to protect others is never larger than the smallest cell still shown, so a shown cell
        # of exactly five would give its size away.
        if shown and len(self.cells[shown[0]]) == THRESHOLD:
            return False
        ceiling = len(self.cells[shown[0]]) * large if shown else total
        others = len(small) - 1
        lowest = max(1, total - (THRESHOLD - 1) * others - ceiling)
        highest = min(THRESHOLD - 1, total - others - THRESHOLD * large)
        return highest - lowest + 1 >= _POSSIBLE_VALUES

    def protect(self, *, total_shown: bool) -> None:
        if total_shown and not self.hidden:
            return
        while (shown := self.shown()) and not self._is_ambiguous():
            self.hidden.add(shown[0])


def _group(cohort: Cohort, index: int) -> _Table:
    cells: defaultdict[str, set[str]] = defaultdict(set)
    for person, groups in cohort.items():
        cells[groups[index]].add(person)
    table = _Table({label: frozenset(people) for label, people in cells.items()})
    table.hidden = {label for label, people in table.cells.items() if len(people) < THRESHOLD}
    return table


def _settle(tables: Sequence[_Table], total: int, total_shown: bool) -> bool:
    """Hide what the rules within one snapshot require; returns whether the total may still be shown."""
    for table in tables:
        table.protect(total_shown=total_shown)
    hiding = [table for table in tables if table.hidden]
    if hiding and (total < _SMALLEST_HIDDEN_SUM or any(not table.shown() for table in hiding)):
        total_shown = False
    if not total_shown:
        # A table that shows every cell shows the total, so one hidden total hides cells in every table.
        for table in tables:
            table.protect(total_shown=False)
    return total_shown


def _split_by_others(
    tables: Sequence[_Table],
    everyone: frozenset[str],
    total_shown: bool,
    known: Sequence[tuple[str, ...]],
    effort: Effort,
) -> tuple[int, str] | None:
    """A figure to hide next, while others say more about a table's hidden cells than their sum.

    The rules that keep a table's own hidden cells ambiguous count on nothing but that sum being known. Judging
    each part separately is not enough: the order in which cells were hidden can still give a small one away.
    """
    names = [(index, label) for index, table in enumerate(tables) for label in table.shown()]
    figures = [*known, *(tables[index].cells[label] for index, label in names), *([everyone] if total_shown else [])]
    for position, table in enumerate(tables):
        labels = sorted(table.hidden)
        if all(len(table.cells[label]) >= THRESHOLD for label in labels):
            continue
        whole = dict.fromkeys(range(len(labels)), 1)
        if all(found == whole for found in known_sums(figures, [table.cells[label] for label in labels], effort)):
            continue
        around = [name for name in names if name[0] != position] or names
        if around or total_shown:
            return min(around, key=lambda name: (len(tables[name[0]].cells[name[1]]), name), default=(-1, ""))
    return None


def _reveals(
    tables: Sequence[_Table],
    everyone: frozenset[str],
    total_shown: bool,
    known: Sequence[tuple[str, ...]],
    effort: Effort,
) -> tuple[int, str] | None:
    """A figure to hide next: the smallest one taking part in a combination that reveals a small group."""
    names: list[tuple[int, str]] = [(-1, "")] if total_shown else []
    names += [(index, label) for index, table in enumerate(tables) for label in table.shown()]
    people = [everyone if index < 0 else tables[index].cells[label] for index, label in names]
    if not names:
        return None
    involved = revealing_combination([*known, *people], THRESHOLD, effort, already_known=len(known))
    if involved is None:
        return None
    new = [names[index - len(known)] for index in involved if index >= len(known)]
    return min(new, key=lambda name: (len(everyone if name[0] < 0 else tables[name[0]].cells[name[1]]), name))


def _changed_by_a_few(everyone: frozenset[str], earlier: Sequence[EarlierFigures]) -> bool:
    """Counted in people and in records, since joining two records also changes the numbers people read."""
    for snapshot in earlier:
        people = len(everyone ^ snapshot.cohort)
        if any(0 < changed < THRESHOLD for changed in (people, people + snapshot.counted_again)):
            return True
    return False


def _public_cells(table: _Table) -> tuple[PublicCell, ...]:
    """A table with nothing to show lists no labels either: a new label would say what changed about a few."""
    if not table.shown():
        return ()
    return tuple(
        PublicCell(label, None if label in table.hidden else len(table.cells[label])) for label in sorted(table.cells)
    )


def _protect(
    tables: Sequence[_Table], everyone: frozenset[str], total_shown: bool, known: Sequence[tuple[str, ...]]
) -> bool:
    """Hide figures until no combination is left; returns whether the total may still be shown."""
    effort = Effort()
    total_shown = _settle(tables, len(everyone), total_shown)
    while (
        unsafe := _split_by_others(tables, everyone, total_shown, known, effort)
        or _reveals(tables, everyone, total_shown, known, effort)
    ) is not None:
        index, label = unsafe
        if index < 0:
            total_shown = False
        else:
            tables[index].hidden.add(label)
        total_shown = _settle(tables, len(everyone), total_shown)
    return total_shown


def build_figures(
    cohort: Cohort, breakdowns: Sequence[Breakdown], earlier: Sequence[EarlierFigures] = ()
) -> PublicFigures:
    """``cohort`` maps each person to their group in every breakdown, in the order of ``breakdowns``."""
    everyone = frozenset(cohort)
    tables = [_group(cohort, index) for index in range(len(breakdowns))]
    total_shown = len(everyone) >= THRESHOLD
    if not total_shown or _changed_by_a_few(everyone, earlier):
        total_shown = False
        for table in tables:
            table.hidden = set(table.cells)
    known = list(dict.fromkeys(people for snapshot in earlier for people in snapshot.shown))
    try:
        total_shown = _protect(tables, everyone, total_shown, known)
    except TooComplexError:
        total_shown = False
        for table in tables:
            table.hidden = set(table.cells)
    return PublicFigures(
        total=len(everyone) if total_shown else None,
        tables=tuple(
            PublicTable(
                breakdown.key,
                breakdown.title,
                breakdown.definition,
                _public_cells(table),
            )
            for breakdown, table in zip(breakdowns, tables, strict=True)
        ),
    )


def shown_sets(cohort: Cohort, figures: PublicFigures) -> tuple[frozenset[str], ...]:
    """The people behind each figure that was published."""
    shown = [frozenset(cohort)] if figures.total is not None else []
    for index, table in enumerate(figures.tables):
        groups = _group(cohort, index).cells
        shown += [groups[cell.label] for cell in table.cells if cell.value is not None]
    return tuple(shown)
