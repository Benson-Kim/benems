"""The figures survey text can name, with their numbers now."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from apps.platform.domain.errors import ConflictError
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.figures import Figure, all_figures, figure, mentioned_in


@dataclass(frozen=True, slots=True)
class CurrentFigure:
    key: str
    label: str
    words: str


def current_figures(*, now: datetime) -> list[CurrentFigure]:
    return [CurrentFigure(item.key, item.label, item.words(now)) for item in all_figures()]


def known_figures(definition: Definition) -> list[Figure]:
    """The figures the survey names. Raises ``ConflictError`` if the system no longer has one of them."""
    found = []
    for key in mentioned_in(definition):
        item = figure(key)
        if item is None:
            raise ConflictError(
                f"The survey names “{{{key}}}”, and the system has no such figure. Change it in a new version."
            )
        found.append(item)
    return found


def words_for(definition: Definition, *, now: datetime) -> dict[str, str]:
    """The number for each figure the survey names. A campaign keeps these, so that everyone answering reads the same
    text and it can still be read later."""
    return {item.key: item.words(now) for item in known_figures(definition)}
