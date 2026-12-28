"""Finds what can be worked out from published figures by adding and subtracting them.

Every published figure is a count of a set of people. Anyone can combine figures, from one table, several
tables or several dates. If some combination depends on only one to four people, it reveals something about
them. People who appear in exactly the same figures cannot be told apart, so they form one block, and the
combinations are the row space of a matrix of figures by blocks. Working modulo a large prime keeps this exact.

A figure lists a person twice when two records of theirs were counted: the number people read includes both.

New figures are compared with every selection of the earlier sets, because each reader knows some sets and not
others. Trying them all is not necessary. Once the new figures add nothing for someone who read everything, a group
they give to someone else is one the earlier sets give together, and that reader lacks a figure it was worked out
from. So the search goes on without each such figure in turn, and without every set that holds it. Only earlier
figures that the new ones depend on can matter, so what is known about other people costs nothing.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Sequence
from dataclasses import dataclass

_PRIME = 2**61 - 1
# A few seconds of work, which one request may take.
MAX_STEPS = 40_000
# Leaving figures out starts a new search after each one, so a single search gets less.
_STEPS_TO_LEAVE_OUT = 20_000

Vector = dict[int, int]


class TooComplexError(Exception):
    """The search was stopped; treat the figures as unsafe."""


@dataclass(slots=True)
class Effort:
    """How much work is left for everything that shares it, so that many short searches cannot add up to a long one."""

    steps: int = MAX_STEPS

    def spend(self) -> None:
        self.steps -= 1
        if self.steps < 0:
            raise TooComplexError


@dataclass(slots=True)
class _Row:
    blocks: Vector
    # How the row was made from the original figures.
    recipe: Vector
    pivot: int


def _combine(target: Vector, source: Vector, factor: int) -> Vector:
    result = dict(target)
    for key, value in source.items():
        total = (result.get(key, 0) - factor * value) % _PRIME
        if total:
            result[key] = total
        else:
            result.pop(key, None)
    return result


def _blocks(figures: Sequence[Collection[str]]) -> tuple[list[int], list[Vector]]:
    """Block sizes, largest first, and each figure as the blocks it contains, with how often it counts them."""
    membership: defaultdict[str, list[int]] = defaultdict(list)
    for index, people in enumerate(figures):
        for person in people:
            membership[person].append(index)
    sizes = Counter(tuple(indexes) for indexes in membership.values())
    ordered = sorted(sizes, key=lambda pattern: (-sizes[pattern], pattern))
    rows: list[Vector] = [{} for _ in figures]
    for block, pattern in enumerate(ordered):
        for index in pattern:
            rows[index][block] = rows[index].get(block, 0) + 1
    return [sizes[pattern] for pattern in ordered], rows


class _Search:
    def __init__(self, sizes: list[int], limit: int, effort: Effort, known: int) -> None:
        self._sizes = sizes
        self._limit = limit
        self._effort = effort
        self._known = known
        # Known figures from which a small group can be worked out without the new ones.
        self._used: set[int] = set()
        # Figures that can be worked out from each other.
        self._dependent: list[Vector] = []
        self._seen: set[frozenset[int]] = set()

    def _weight(self, blocks: Vector) -> int:
        return sum(self._sizes[block] for block in blocks)

    def _place(self, rows: list[_Row], source: _Row, pivot: int) -> tuple[list[_Row], _Row]:
        """``source`` scaled to 1 at ``pivot``, and ``rows`` with that block cleared from each."""
        inverse = pow(source.blocks[pivot], -1, _PRIME)
        placed = _Row(
            {block: value * inverse % _PRIME for block, value in source.blocks.items()},
            {figure: value * inverse % _PRIME for figure, value in source.recipe.items()},
            pivot,
        )
        cleared = []
        for row in rows:
            factor = row.blocks.get(pivot, 0)
            if factor:
                self._effort.spend()
                blocks = _combine(row.blocks, placed.blocks, factor)
                row = _Row(blocks, _combine(row.recipe, placed.recipe, factor), row.pivot)
            cleared.append(row)
        return cleared, placed

    def reduce(self, figures: list[Vector]) -> list[_Row]:
        """Reduced echelon form, largest blocks first: a row whose pivot is small has only small blocks."""
        waiting = [_Row(figure, {index: 1}, -1) for index, figure in enumerate(figures) if figure]
        done: list[_Row] = []
        for block in range(len(self._sizes)):
            position = next((i for i, row in enumerate(waiting) if block in row.blocks), None)
            if position is None:
                continue
            source = waiting.pop(position)
            waiting, _ = self._place(waiting, source, block)
            self._dependent += [row.recipe for row in waiting if not row.blocks]
            waiting = [row for row in waiting if row.blocks]
            done, placed = self._place(done, source, block)
            done.append(placed)
        return done

    def find(self, rows: list[_Row], budget: int, removed: frozenset[int] = frozenset()) -> Vector | None:
        """A combination resting on at most ``budget`` people, given that ``removed`` blocks are already spent.

        Any such combination uses a pivot block of every basis, so it is enough to try each pivot in turn.
        ``reduce`` takes the known figures first, so a recipe names only them exactly when they give the result alone.
        """
        for row in rows:
            if self._weight(row.blocks) <= budget:
                if max(row.recipe) >= self._known:
                    return row.recipe
                self._used.update(row.recipe)
        if removed in self._seen:
            return None
        self._seen.add(removed)
        for position, row in enumerate(rows):
            left = budget - self._sizes[row.pivot]
            if left < 1:
                continue
            rest = {block: value for block, value in row.blocks.items() if block != row.pivot}
            self._effort.spend()
            others = rows[:position] + rows[position + 1 :]
            if rest:
                others, moved = self._place(others, _Row(rest, row.recipe, row.pivot), min(rest))
                others.append(moved)
            found = self.find(others, left, removed | {row.pivot})
            if found is not None:
                return found
        return None

    def run(self, figures: list[Vector]) -> Vector | None:
        rows = [row for row in self.reduce(figures) if self._sizes[row.pivot] < self._limit]
        return self.find(rows, self._limit - 1)

    def worth_leaving_out(self) -> set[int]:
        """After a search that found nothing: the known figures without which the new ones may still give a group."""
        reached: set[int] = set()
        apart = [set(recipe) for recipe in self._dependent]
        while linked := [some for some in apart if max(some) >= self._known or not some.isdisjoint(reached)]:
            reached.update(*linked)
            apart = [some for some in apart if some not in linked]
        return self._used & reached


def revealing_combination(
    figures: Sequence[Collection[str]],
    limit: int,
    effort: Effort | None = None,
    *,
    earlier: Sequence[Sequence[Collection[str]]] = (),
) -> frozenset[int] | None:
    """The indexes of figures that together reveal a group of fewer than ``limit`` people, or None.

    They reveal it to someone who read any of the ``earlier`` sets, each as a whole, and could not work it out from
    those alone. Sets that were read cannot be taken back, so what they reveal by themselves is left out."""
    effort = effort or Effort()
    holders: defaultdict[tuple[str, ...], set[int]] = defaultdict(set)
    for number, shown in enumerate(earlier):
        for figure in shown:
            holders[tuple(figure)].add(number)
    waiting = [frozenset(range(len(earlier)))]
    tried = set(waiting)
    while waiting:
        effort.spend()
        read = waiting.pop()
        known = [figure for figure, sets in holders.items() if not sets.isdisjoint(read)]
        sizes, rows = _blocks([*known, *figures])
        search = _Search(sizes, limit, effort, len(known))
        recipe = search.run(rows)
        if recipe is not None:
            return frozenset(index - len(known) for index in recipe if index >= len(known))
        fewer = {read - holders[known[index]] for index in search.worth_leaving_out()} - tried
        tried |= fewer
        waiting += fewer
    return None


def withheld(known: Sequence[Collection[str]], wanted: Sequence[Collection[str]], limit: int) -> set[int]:
    """Which of ``wanted`` to leave out, so that nothing given out, added or subtracted, rests on a few people."""
    left_out: set[int] = set()
    while True:
        offered = [index for index in range(len(wanted)) if index not in left_out]
        try:
            revealing = revealing_combination(
                [*known, *(wanted[index] for index in offered)], limit, Effort(_STEPS_TO_LEAVE_OUT)
            )
        except TooComplexError:
            return set(range(len(wanted)))
        if revealing is None:
            return left_out
        blamed = [offered[index - len(known)] for index in revealing if index >= len(known)]
        if not blamed:
            return set(range(len(wanted)))
        left_out.add(min(blamed, key=lambda index: (len(wanted[index]), index)))


def _reduced(vector: Vector, recipe: Vector, basis: Sequence[_Row], effort: Effort) -> tuple[Vector, Vector]:
    for row in basis:
        factor = vector.get(row.pivot, 0)
        if factor:
            effort.spend()
            vector, recipe = _combine(vector, row.blocks, factor), _combine(recipe, row.recipe, factor)
    return vector, recipe


def _scaled(vector: Vector, recipe: Vector) -> _Row:
    pivot = min(vector)
    inverse = pow(vector[pivot], -1, _PRIME)
    return _Row(
        {key: value * inverse % _PRIME for key, value in vector.items()},
        {key: value * inverse % _PRIME for key, value in recipe.items()},
        pivot,
    )


def known_sums(
    figures: Sequence[Collection[str]], cells: Sequence[Collection[str]], effort: Effort | None = None
) -> list[Vector]:
    """Everything the figures say about cells they leave out: each result maps cells to how often they count
    in a sum that can be worked out. Every other such sum is a combination of these."""
    _, rows = _blocks([*figures, *cells])
    effort = effort or Effort()
    basis: list[_Row] = []
    sums: list[_Row] = []
    for index, row in enumerate(rows):
        cell = index - len(figures)
        vector, recipe = _reduced(row, {cell: 1} if cell >= 0 else {}, basis, effort)
        if vector:
            basis.append(_scaled(vector, recipe))
        elif recipe:
            found, _ = _reduced(recipe, {}, sums, effort)
            new = _scaled(found, {})
            sums = [_Row(_combine(old.blocks, new.blocks, old.blocks.get(new.pivot, 0)), {}, old.pivot) for old in sums]
            sums.append(new)
    return [found.blocks for found in sums]
