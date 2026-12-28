"""Numbers the system keeps, which a survey's text names in single braces, such as ``{awarded_students}``.

The app that owns a number registers it. Double braces repeat an earlier answer instead.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime

from apps.surveys.domain.definition import Definition
from apps.surveys.domain.limits import MIN_FIGURE
from apps.surveys.domain.questions import (
    ConsentAcknowledgment,
    LikertScale,
    MatrixGrid,
    MultiSelect,
    Numeric,
    Question,
    SingleSelect,
)
from apps.surveys.domain.rich_text import Runs, text_of

_MENTION = re.compile(r"(?<!\{)\{([^{}\n]{1,64})\}(?!\})")


@dataclass(frozen=True, slots=True)
class Figure:
    key: str
    label: str
    # Counts for the whole organization, whoever asks.
    count: Callable[[datetime], int]

    def words(self, now: datetime) -> str:
        """A handful of people could be recognized from their exact number."""
        found = self.count(now)
        return f"{found:,}" if found >= MIN_FIGURE else f"fewer than {MIN_FIGURE}"


_figures: dict[str, Figure] = {}


def register_figure(figure: Figure) -> None:
    _figures[figure.key] = figure


def unregister_figure(key: str) -> None:
    _figures.pop(key, None)


def figure(key: str) -> Figure | None:
    return _figures.get(key)


def all_figures() -> list[Figure]:
    return sorted(_figures.values(), key=lambda item: item.label)


def mentions(*texts: str) -> list[str]:
    """What stands in single braces, each once, whether or not there is such a figure."""
    return list(dict.fromkeys(name for text in texts for name in _MENTION.findall(text)))


def mentioned_in(definition: Definition) -> list[str]:
    asked = (text for question in definition.questions for text in (question.label, question.help_text))
    return mentions(*definition.introduction_lines, *asked)


def fixed_texts(question: Question) -> list[str]:
    """The texts of a question that take no figure: answers are kept and counted by them, or people accept them."""
    match question:
        case SingleSelect() | MultiSelect():
            return [option.label for option in question.options]
        case MatrixGrid():
            return [choice.label for choice in (*question.rows, *question.columns)]
        case LikertScale():
            return [question.min_label, question.max_label]
        case Numeric():
            return [question.unit]
        case ConsentAcknowledgment():
            return [question.statement_text]
        case _:
            return []


def fill_runs(runs: Runs, words: Mapping[str, str]) -> Runs:
    """A figure is read across formatting, and its number looks like the figure's first character."""
    line = text_of(runs)
    found = [mention for mention in _MENTION.finditer(line) if mention[1] in words]
    kept = []
    start = 0
    for run in runs:
        at, end = start, start + len(run.text)
        text = ""
        for mention in found:
            if mention.start() < end and mention.end() > start:
                text += line[at : mention.start()]
                text += words[mention[1]] if mention.start() >= start else ""
                at = min(mention.end(), end)
        text += line[at:end]
        if text:
            kept.append(replace(run, text=text))
        start = end
    return tuple(kept)


def filled(definition: Definition, words: Mapping[str, str]) -> Definition:
    """``definition`` with each figure in ``words`` written out."""
    if not words:
        return definition

    def write(text: str) -> str:
        return _MENTION.sub(lambda found: words.get(found[1], found[0]), text)

    introduction = definition.introduction
    return replace(
        definition,
        introduction=write(introduction)
        if isinstance(introduction, str)
        else introduction.rewritten(lambda runs: fill_runs(runs, words)),
        questions=tuple(
            replace(question, label=write(question.label), help_text=write(question.help_text))
            for question in definition.questions
        ),
    )
