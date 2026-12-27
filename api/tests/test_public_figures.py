"""Attempts to recover hidden public figures: by arithmetic within a table, across tables and across dates,
and by someone who knows the rules and tries every possible input."""

from __future__ import annotations

import itertools
import random
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from fractions import Fraction

import pytest

from apps.publications.domain.disclosure import Effort, known_sums, revealing_combination
from apps.publications.domain.figures import (
    THRESHOLD,
    Breakdown,
    EarlierFigures,
    PublicFigures,
    build_figures,
    shown_sets,
)

YEAR = Breakdown("year", "By year", "")
STATUS = Breakdown("status", "By status", "")


def cohort(**sizes: int) -> dict[str, tuple[str, ...]]:
    return {f"{label}{n}": (label,) for label, size in sizes.items() for n in range(size)}


def values(figures: PublicFigures, table: int = 0) -> dict[str, int | None]:
    """A table with nothing to show has no cells at all."""
    return {cell.label: cell.value for cell in figures.tables[table].cells}


def as_earlier(people: Mapping[str, tuple[str, ...]], figures: PublicFigures) -> EarlierFigures:
    return EarlierFigures(frozenset(people), tuple(map(tuple, shown_sets(people, figures))))


def smallest_group_by_arithmetic(figures: Sequence[Collection[str]]) -> int:
    """An independent attacker: adds, ignores or subtracts each figure, and looks at whom the result rests on."""
    smallest = 10**9
    for signs in itertools.product((-1, 0, 1), repeat=len(figures)):
        balance: defaultdict[str, int] = defaultdict(int)
        for sign, people in zip(signs, figures, strict=True):
            if sign:
                for person in people:
                    balance[person] += sign
        size = sum(1 for amount in balance.values() if amount)
        if size:
            smallest = min(smallest, size)
    return smallest


def test_ordinary_tables_are_published_as_they_are() -> None:
    figures = build_figures(cohort(a=10, b=20), [YEAR])
    assert figures.total == 30
    assert values(figures) == {"a": 10, "b": 20}


def test_one_small_cell_takes_the_next_smallest_with_it() -> None:
    figures = build_figures(cohort(a=3, b=8, c=20, d=30), [YEAR])
    assert values(figures) == {"a": None, "b": None, "c": 20, "d": 30}
    assert figures.total == 61


@pytest.mark.parametrize("sizes", [{"a": 1, "b": 5}, {"a": 4, "b": 4}, {"a": 3, "b": 30}, {"a": 4}])
def test_a_total_that_would_give_the_hidden_cells_away_is_hidden(sizes: dict[str, int]) -> None:
    figures = build_figures(cohort(**sizes), [YEAR])
    assert (figures.total, values(figures)) == (None, {})


def test_a_group_of_fewer_than_five_publishes_nothing() -> None:
    figures = build_figures(cohort(a=2, b=2), [YEAR])
    assert (figures.total, values(figures)) == (None, {})


def test_equal_small_cells_cannot_be_solved_from_their_sum() -> None:
    figures = build_figures(cohort(a=4, b=4, c=4, d=4, e=5, f=30), [YEAR])
    assert values(figures) == {"a": None, "b": None, "c": None, "d": None, "e": None, "f": 30}


def _everyone_in(schools: Mapping[str, int], counties: Mapping[str, str]) -> dict[str, tuple[str, ...]]:
    return {f"{school}{n}": (school, counties[school]) for school, size in schools.items() for n in range(size)}


def test_a_nested_table_cannot_be_subtracted_from_the_other() -> None:
    schools = {"A": 4, "B": 6, "C": 20, "D": 30, "E": 25}
    counties = {"A": "X", "C": "X", "D": "X", "B": "Y", "E": "Y"}
    people = _everyone_in(schools, counties)
    figures = build_figures(people, [YEAR, STATUS])
    assert smallest_group_by_arithmetic(shown_sets(people, figures)) >= THRESHOLD
    shown = values(figures)
    assert None in (values(figures, 1).get("X"), shown["C"], shown["D"])


def test_a_hidden_total_hides_cells_in_every_table() -> None:
    people = {f"p{n}": ("only" if n else "rare", "x" if n % 2 else "y") for n in range(40)}
    figures = build_figures(people, [YEAR, STATUS])
    assert figures.total is None
    for table in range(2):
        assert values(figures, table) == {} or sum(value is None for value in values(figures, table).values()) >= 2


@pytest.mark.parametrize("change", [1, 4])
def test_a_change_of_a_few_people_hides_the_whole_snapshot(change: int) -> None:
    before = cohort(a=20, b=30)
    earlier = as_earlier(before, build_figures(before, [YEAR]))
    after = cohort(a=20, b=30 + change)
    figures = build_figures(after, [YEAR], [earlier])
    assert (figures.total, values(figures)) == (None, {})


def test_the_name_of_a_group_that_one_person_joined_is_not_listed() -> None:
    before = cohort(a=20, b=30)
    earlier = as_earlier(before, build_figures(before, [YEAR]))
    assert "withdrawn" not in repr(build_figures(cohort(a=20, b=30, withdrawn=1), [YEAR], [earlier]))


def test_five_new_people_in_one_group_can_be_published() -> None:
    before = cohort(a=20, b=30)
    earlier = as_earlier(before, build_figures(before, [YEAR]))
    assert build_figures(cohort(a=20, b=35), [YEAR], [earlier]).total == 55


def test_the_oldest_snapshot_still_counts() -> None:
    first, second = cohort(a=20, b=30), cohort(a=20, b=60)
    history = [as_earlier(first, build_figures(first, [YEAR])), as_earlier(second, build_figures(second, [YEAR]))]
    figures = build_figures(cohort(a=20, b=31), [YEAR], history)
    assert (figures.total, values(figures)) == (None, {})


def test_a_few_people_moving_between_groups_stay_hidden() -> None:
    before = cohort(a=20, b=30, c=40)
    earlier = as_earlier(before, build_figures(before, [YEAR]))
    after = {**before, "a0": ("b",), "a1": ("b",)}
    figures = build_figures(after, [YEAR], [earlier])
    assert values(figures) == {"a": None, "b": None, "c": 40}


def test_joiners_spread_over_hidden_groups_cannot_be_summed() -> None:
    before = cohort(a=20, b=30, c=40)
    earlier = as_earlier(before, build_figures(before, [YEAR]))
    after = cohort(a=21, b=31, c=48)
    figures = build_figures(after, [YEAR], [earlier])
    assert smallest_group_by_arithmetic([*earlier.shown, *shown_sets(after, figures)]) >= THRESHOLD


def test_figures_about_nearly_the_same_people_under_another_name_are_compared() -> None:
    graduates = cohort(a=20, b=30)
    earlier = as_earlier(graduates, build_figures(graduates, [YEAR]))
    active = {person: ("all",) for person in list(graduates)[2:]}
    assert build_figures(active, [STATUS], [earlier]).total is None


@pytest.mark.parametrize("seed", range(25))
def test_no_arithmetic_on_a_series_reveals_a_small_group(seed: int) -> None:
    chance = random.Random(seed)  # noqa: S311 (repeatable test data)
    people = {f"p{n}": (chance.choice("abc"), chance.choice("xy")) for n in range(chance.randint(25, 60))}
    history: list[EarlierFigures] = []
    joined = len(people)
    for _ in range(2):
        figures = build_figures(people, [YEAR, STATUS], history)
        history.append(as_earlier(people, figures))
        for person in chance.sample(sorted(people), chance.randint(0, 9)):
            if chance.random() < 0.5:
                del people[person]
            else:
                people[person] = (chance.choice("abc"), chance.choice("xy"))
        for _ in range(chance.randint(0, 9)):
            joined += 1
            people[f"p{joined}"] = (chance.choice("abc"), chance.choice("xy"))
    published = list(dict.fromkeys(people for snapshot in history for people in snapshot.shown))
    assert smallest_group_by_arithmetic(published[:11]) >= THRESHOLD


@pytest.mark.parametrize(("count", "largest"), [(3, 14), (4, 9), (5, 6)])
def test_someone_who_knows_the_rules_cannot_solve_for_a_hidden_cell(count: int, largest: int) -> None:
    """Runs every input of this shape and groups them by what is published. For each result, every hidden
    cell must have at least two values that would have led to it."""
    labels = "abcde"[:count]
    possible: defaultdict[tuple[int | None, ...], list[set[int]]] = defaultdict(lambda: [set() for _ in labels])
    for sizes in itertools.product(range(1, largest + 1), repeat=count):
        figures = build_figures(cohort(**dict(zip(labels, sizes, strict=True))), [YEAR])
        result = (figures.total, *(values(figures).get(label) for label in labels))
        for seen, size in zip(possible[result], sizes, strict=True):
            seen.add(size)
    solved = {
        result: sizes
        for result, sizes in possible.items()
        if any(value is None and len(seen) < 2 for value, seen in zip(result[1:], sizes, strict=True))
    }
    assert solved == {}


def small_groups_given_away(possible: Mapping[str, Sequence[set[int]]]) -> list[str]:
    """Results that only one size of some small group could have led to. A group nobody is in has no size."""
    return [
        result
        for result, sizes in possible.items()
        if any(len(seen) == 1 and 0 < min(seen) < THRESHOLD for seen in sizes)
    ]


@pytest.mark.parametrize("counties", ["XYYY", "XXYY", "XYZZ"])
def test_a_nested_table_does_not_help_someone_who_knows_the_rules(counties: str) -> None:
    """The same search when every group of one table lies inside a group of the other, such as schools inside
    counties. A shown county can give a hidden school of five or more away, but never a smaller one."""
    schools = "ABCD"
    county_of = dict(zip(schools, counties, strict=True))
    possible: defaultdict[str, list[set[int]]] = defaultdict(lambda: [set() for _ in schools])
    for sizes in itertools.product(range(1, 10), repeat=4):
        figures = build_figures(_everyone_in(dict(zip(schools, sizes, strict=True)), county_of), [YEAR, STATUS])
        for seen, size in zip(possible[repr(figures)], sizes, strict=True):
            seen.add(size)
    assert small_groups_given_away(possible) == []


def test_crossing_tables_do_not_help_someone_who_knows_the_rules() -> None:
    """Every way to spread up to four people over each pairing of three groups with two others."""
    pairs = list(itertools.product("ABC", "XY"))
    possible: defaultdict[str, list[set[int]]] = defaultdict(lambda: [set() for _ in "ABCXY"])
    for sizes in itertools.product(range(5), repeat=len(pairs)):
        people = {f"{pair}{n}": pair for pair, size in zip(pairs, sizes, strict=True) for n in range(size)}
        figures = build_figures(people, [YEAR, STATUS])
        for seen, group in zip(possible[repr(figures)], "ABCXY", strict=True):
            seen.add(sum(size for pair, size in zip(pairs, sizes, strict=True) if group in pair))
    assert small_groups_given_away(possible) == []


def test_known_sums_are_the_ones_that_can_be_worked_out() -> None:
    a, b, c, d = (frozenset(f"{name}{n}" for n in range(size)) for name, size in zip("abcd", (5, 7, 7, 4), strict=True))
    assert known_sums([a | b | c | d, c], [a, b, d]) == [{0: 1, 1: 1, 2: 1}]
    assert known_sums([a | b | c | d, c, a], [a, b, d]) == [{0: 1}, {1: 1, 2: 1}]
    assert known_sums([a, c], [b, d]) == []


def rank(rows: list[list[int]]) -> int:
    matrix = [[Fraction(value) for value in row] for row in rows]
    rank = 0
    for column in range(len(matrix[0]) if matrix else 0):
        pivot = next((r for r in range(rank, len(matrix)) if matrix[r][column]), None)
        if pivot is None:
            continue
        matrix[rank], matrix[pivot] = matrix[pivot], matrix[rank]
        for r in range(rank + 1, len(matrix)):
            factor = matrix[r][column] / matrix[rank][column]
            matrix[r] = [a - factor * b for a, b in zip(matrix[r], matrix[rank], strict=True)]
        rank += 1
    return rank


def _reveals_by_definition(figures: list[frozenset[str]]) -> bool:
    """Exact and slow: leaving out some one to four people makes a figure depend on the others."""
    people = sorted(frozenset().union(*figures))
    full = rank([[int(person in figure) for person in people] for figure in figures])
    for size in range(1, THRESHOLD):
        for left_out in itertools.combinations(people, size):
            kept = [person for person in people if person not in left_out]
            if rank([[int(person in figure) for person in kept] for figure in figures]) < full:
                return True
    return False


@pytest.mark.parametrize("seed", range(40))
def test_the_search_agrees_with_the_exact_definition(seed: int) -> None:
    chance = random.Random(seed)  # noqa: S311 (repeatable test data)
    blocks = [frozenset(f"{b}.{n}" for n in range(chance.randint(1, 3))) for b in range(5)]
    figures = [frozenset().union(*chance.sample(blocks, chance.randint(1, 4))) for _ in range(3)]
    found = revealing_combination(figures, THRESHOLD)
    assert (found is not None) is _reveals_by_definition(figures)


def test_a_search_that_grows_too_long_hides_everything_instead(monkeypatch: pytest.MonkeyPatch) -> None:
    people = [f"p{number}" for number in range(60)]
    cohort = {person: ("even" if number % 2 else "odd",) for number, person in enumerate(people[:40])}
    before = [
        EarlierFigures(frozenset(people[start : start + 30]), (tuple(people[start : start + 30]),))
        for start in range(0, 30, 6)
    ]
    breakdowns = [Breakdown("parity", "Parity", "")]
    assert build_figures(cohort, breakdowns, before).total == 40
    monkeypatch.setattr("apps.publications.domain.figures.Effort", lambda: Effort(5))
    stopped = build_figures(cohort, breakdowns, before)
    assert stopped.total is None
    assert stopped.tables[0].cells == ()


def test_every_part_of_a_search_uses_up_the_same_limit() -> None:
    a, b, c, d = (frozenset(f"{group}{number}" for number in range(5)) for group in "abcd")
    effort = Effort(100)
    known_sums([a | b | c | d, c], [a, b, d], effort)
    after_sums = effort.steps
    revealing_combination([a | b, b | c, c | d], THRESHOLD, effort)
    assert effort.steps < after_sums < 100
