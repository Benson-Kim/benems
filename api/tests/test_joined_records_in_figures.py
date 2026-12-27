"""Two records of one person may both have been counted before they were joined. What people read then stays as it
was, so later figures are compared with those numbers, and one join never hides figures about other people."""

from __future__ import annotations

import itertools
import json
import random
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence

import pytest

from apps.publications.domain.figures import (
    THRESHOLD,
    Breakdown,
    Cohort,
    EarlierFigures,
    PublicFigures,
    build_figures,
    shown_sets,
)
from apps.publications.services.membership import Recalled, earlier_figures, members_of
from tests.test_public_figures import rank

pytestmark = pytest.mark.security_authz

TABLES = [Breakdown("stage", "Stage", ""), Breakdown("county", "County", "")]
Kept = Mapping[str, list[int]]


def _group(name: str, size: int, stage: str, county: str) -> dict[str, tuple[str, ...]]:
    return {f"{name}{number}": (stage, county) for number in range(size)}


def _keep(cohort: Cohort, earlier: Sequence[EarlierFigures] = ()) -> tuple[PublicFigures, Kept]:
    figures = build_figures(cohort, TABLES, earlier)
    return figures, members_of(cohort, shown_sets(cohort, figures))


def _earlier(joined: Mapping[str, str], *kept: Kept) -> list[EarlierFigures]:
    return earlier_figures(Recalled(0, len(kept), [json.dumps(one) for one in kept], joined))


def _now(cohort: Cohort, joined: Mapping[str, str]) -> Cohort:
    return {person: groups for person, groups in cohort.items() if person not in joined}


def _numbers(figures: PublicFigures) -> list[int | None]:
    return [figures.total, *(cell.value for table in figures.tables for cell in table.cells)]


def test_a_join_never_hides_figures_about_other_people() -> None:
    before = _group("a", 9, "College", "Kisii") | _group("b", 9, "Secondary", "Kisumu")
    first, kept = _keep(before)
    assert _numbers(first) == [18, 9, 9, 9, 9]
    others = _group("c", 30, "College", "Nakuru") | _group("d", 30, "Secondary", "Kitui")
    assert _numbers(_keep(others, _earlier({"a0": "b0"}, kept))[0]) == [60, 30, 30, 30, 30]


def test_a_join_across_several_sets_never_hides_figures_about_other_people() -> None:
    """The first total is one of its own groups and the second set together, before and after the join."""
    college, secondary = _group("a", 9, "College", "Kisii"), _group("b", 9, "Secondary", "Kisumu")
    _, everyone = _keep(college | secondary)
    _, only_college = _keep(college, _earlier({}, everyone))
    others = _group("c", 30, "College", "Nakuru") | _group("d", 30, "Secondary", "Kitui")
    for joined in ({"a0": "b0"}, {"b0": "a0"}):
        assert _keep(others, _earlier(joined, everyone, only_college))[0].total == 60


def test_a_group_that_a_join_made_too_small_never_hides_figures_about_other_people() -> None:
    _, kept = _keep(_group("a", 5, "College", "Kisii") | _group("b", 9, "Secondary", "Kisumu"))
    others = _group("c", 30, "College", "Nakuru") | _group("d", 30, "Secondary", "Kitui")
    assert _keep(others, _earlier({"a0": "a1"}, kept))[0].total == 60


def test_the_same_people_after_a_join_are_not_shown_one_fewer() -> None:
    before = _group("a", 9, "College", "Kisii") | _group("b", 9, "Secondary", "Kisumu")
    first, kept = _keep(before)
    assert first.total == 18
    joined = {"a0": "a1"}
    later, _ = _keep(_now(before, joined), _earlier(joined, kept))
    assert _numbers(later) == [None]


@pytest.mark.parametrize(("newcomers", "is_shown"), [(1, False), (4, False), (9, True)])
def test_newcomers_after_a_join_are_shown_only_when_there_are_enough(newcomers: int, is_shown: bool) -> None:
    before = _group("a", 9, "College", "Kisii") | _group("b", 9, "Secondary", "Kisumu")
    _, kept = _keep(before)
    joined = {"a0": "a1"}
    after = {**_now(before, joined), **_group("n", newcomers, "College", "Kisii")}
    assert (_keep(after, _earlier(joined, kept))[0].total is not None) is is_shown


def _tells_something_new(earlier: Sequence[Counter[str]], new: Sequence[frozenset[str]]) -> bool:
    """Exact and slow: whether the numbers people read, taken together, say something about one to four people that
    the earlier numbers alone did not."""
    figures = [*earlier, *map(Counter, new)]
    alike = Counter(tuple(figure[person] for figure in figures) for person in {name for one in figures for name in one})
    small = [group for group, size in alike.items() if size < THRESHOLD]
    for count in range(1, THRESHOLD):
        for few in itertools.combinations(small, count):
            if sum(alike[group] for group in few) >= THRESHOLD:
                continue
            others = [group for group in alike if group not in few]
            # How many independent facts about nobody but these few the numbers give.
            said = [
                rank([[group[n] for group in alike] for n in range(size)])
                - rank([[group[n] for group in others] for n in range(size)])
                for size in (len(earlier), len(figures))
            ]
            if said[1] > said[0]:
                return True
    return False


def _tried(seed: int) -> tuple[list[Counter[str]], tuple[frozenset[str], ...]]:
    """Two sets, a join of up to three pairs of records, and a third set: every number read before and after."""
    chance = random.Random(seed)  # noqa: S311 (repeatable test data)
    people = [f"p{number}" for number in range(40)]
    groups = {person: (chance.choice("xy"), chance.choice("vw")) for person in people}
    pairs = chance.sample(people, 6)
    joined = dict(zip(pairs[:3], pairs[3:], strict=True)) if seed % 2 else {pairs[0]: pairs[3]}

    kept: list[Kept] = []
    for left_out in (0, chance.choice((0, 8, 12))):
        some = {person: groups[person] for person in people[left_out:]}
        kept.append(_keep(some, _earlier({}, *kept))[1])
    read: list[Counter[str]] = []
    for one in kept:
        figures: defaultdict[int, Counter[str]] = defaultdict(Counter)
        for counted_as, positions in one.items():
            for position in positions:
                figures[position][joined.get(counted_as, counted_as)] += 1
        read += figures.values()

    still = {person: groups[person] for person in people[: chance.choice((40, 33, 30))]}
    newcomers = {f"n{number}": (chance.choice("xy"), "v") for number in range(chance.choice((0, 4, 9, 15)))}
    cohort = {**_now(still, joined), **newcomers}
    return read, shown_sets(cohort, build_figures(cohort, TABLES, _earlier(joined, *kept)))


@pytest.mark.parametrize("seed", range(60))
def test_the_numbers_people_read_never_tell_something_new_about_a_few(seed: int) -> None:
    assert not _tells_something_new(*_tried(seed))


def test_the_tried_sets_do_show_figures() -> None:
    """Without this, hiding everything would pass."""
    assert sum(bool(shown) for _, shown in map(_tried, range(60))) >= 15
