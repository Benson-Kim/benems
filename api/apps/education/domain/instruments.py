"""The survey questionnaires graduates answer. A published version never changes; a new one is added."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.domain.text import has_hidden_characters

SCALE = ("1", "2", "3", "4", "5")
MAX_ANSWER = 1000


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    text: str
    kind: Literal["scale", "text"]


@dataclass(frozen=True, slots=True)
class Instrument:
    id: str
    version: int
    title: str
    questions: tuple[Question, ...]

    def accept(self, answers: Mapping[str, str]) -> dict[str, str]:
        """The trimmed answers, or a ValidationError naming the first question that is not answered properly."""
        if set(answers) - {question.id for question in self.questions}:
            raise ValidationError("The answers include a question this survey does not ask.")
        kept: dict[str, str] = {}
        for question in self.questions:
            answer = answers.get(question.id, "").strip()
            problem = _problem(question, answer)
            if problem:
                raise ValidationError(problem, details={"question": question.id})
            kept[question.id] = answer
        return kept


def _problem(question: Question, answer: str) -> str | None:
    if not answer:
        return f'Answer every question before sending. "{question.text}" has no answer.'
    if question.kind == "scale" and answer not in SCALE:
        return f'Choose a number from 1 to 5 for "{question.text}".'
    if len(answer) > MAX_ANSWER:
        return f"Keep each answer under {MAX_ANSWER} characters."
    if has_hidden_characters(answer):
        return "Text must not contain control or invisible formatting characters."
    return None


_SETTLED = Question("work", "How settled do you feel in your current work or study?", "scale")
_SUPPORT = Question("support", "What support would help you most right now?", "text")

INSTRUMENTS: tuple[Instrument, ...] = (
    Instrument("INS-CHECKIN", 1, "Graduate check-in", (_SETTLED, _SUPPORT)),
    Instrument(
        "INS-CHECKIN",
        2,
        "Graduate check-in",
        (_SETTLED, Question("goal", "What is one goal you are working towards this term?", "text"), _SUPPORT),
    ),
    Instrument(
        "INS-MENTOR",
        1,
        "Mentoring feedback",
        (
            Question("useful", "How useful were your mentoring sessions this term?", "scale"),
            Question("change", "What would you change about mentoring?", "text"),
        ),
    ),
)


def instrument(instrument_id: str, version: int) -> Instrument:
    for item in INSTRUMENTS:
        if item.id == instrument_id and item.version == version:
            return item
    raise NotFoundError("This survey version is not available.")


def latest_instrument(instrument_id: str) -> Instrument:
    versions = [item for item in INSTRUMENTS if item.id == instrument_id]
    if not versions:
        raise NotFoundError("This survey is not available.")
    return max(versions, key=lambda item: item.version)
