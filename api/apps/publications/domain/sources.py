"""Whom public figures count. The app that owns the people registers a source; this app decides what is shown."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol

from apps.publications.domain.figures import Breakdown, Cohort


@dataclass(frozen=True, slots=True)
class Person:
    # The same person must have the same id in every source, such as "beneficiary:<uuid>": that is how figures
    # about nearly the same people under different names are recognized.
    subject_id: str
    # The person's group in each of the source's breakdowns, in the same order.
    groups: tuple[str, ...]


class CohortSource(Protocol):
    @property
    def key(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def coverage(self) -> str:
        """Who is counted, in words for the public."""
        ...

    @property
    def definition_version(self) -> str: ...

    @property
    def breakdowns(self) -> tuple[Breakdown, ...]: ...

    def people(self) -> Iterable[Person]:
        """Everyone counted today, whoever asks: public figures do not depend on the reader's access."""
        ...


_sources: dict[str, CohortSource] = {}


def register_source(source: CohortSource) -> None:
    keys = [breakdown.key for breakdown in source.breakdowns]
    if len(set(keys)) != len(keys):
        raise ValueError(f"Source {source.key!r} needs breakdowns with different keys.")
    _sources[source.key] = source


def unregister_source(key: str) -> None:
    _sources.pop(key, None)


def source(key: str) -> CohortSource | None:
    return _sources.get(key)


def all_sources() -> list[CohortSource]:
    return sorted(_sources.values(), key=lambda item: item.title)


def as_cohort(people: Iterable[Person], breakdowns: int) -> Cohort:
    cohort: dict[str, tuple[str, ...]] = {}
    for person in people:
        if person.subject_id in cohort or len(person.groups) != breakdowns:
            raise ValueError("Each person must appear once, with one group for every breakdown.")
        cohort[person.subject_id] = person.groups
    return cohort
