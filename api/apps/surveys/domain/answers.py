"""What is taken from someone answering a survey, and what is refused."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from apps.platform.domain.errors import ValidationError
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.logic import visible_questions
from apps.surveys.domain.questions import FREE_TEXT, Answer, Answers, EvidenceReference


@dataclass(frozen=True, slots=True)
class Accepted:
    """A finished survey's answers, apart by how each is kept: as they are, sealed, or as links to files."""

    structured: Answers
    text: dict[str, str]
    files: dict[str, list[str]]


def _refuse(problems: Mapping[str, str]) -> None:
    if problems:
        raise ValidationError(
            "Some answers need attention.",
            details={"fields": [{"field": name, "message": text, "type": "answer"} for name, text in problems.items()]},
        )


def _refuse_unknown(definition: Definition, given: Mapping[str, object]) -> None:
    if any(definition.question(name) is None for name in given):
        raise ValidationError("An answer was sent for a question that is not in this survey.")


def check_draft(definition: Definition, given: Mapping[str, object], today: date) -> Answers:
    """The answers so far. One that is not yet valid is refused only if it could never have been typed there."""
    _refuse_unknown(definition, given)
    kept: Answers = {}
    for question in definition.questions:
        raw = given.get(question.id)
        if raw is None:
            continue
        try:
            answer = question.clean(raw, today)
        except ValidationError:
            answer = _as_typed(raw)
        if answer is not None:
            kept[question.id] = answer
    return kept


def _as_typed(raw: object) -> Answer:
    """An answer still being worked on, such as a number out of range or too few choices."""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list) and all(isinstance(item, str) for item in raw):
        return raw
    if isinstance(raw, dict) and all(isinstance(item, str | bool) for item in raw.values()):
        return raw
    raise ValidationError("This answer is not in the form the question asks for.")


def accept(definition: Definition, given: Mapping[str, object], today: date) -> Accepted:
    """Check every answer, and refuse any for a question these answers never lead to."""
    _refuse_unknown(definition, given)
    problems: dict[str, str] = {}
    answers: Answers = {}
    for question in definition.questions:
        raw = given.get(question.id)
        if raw is None:
            continue
        try:
            answer = question.clean(raw, today)
        except ValidationError as error:
            problems[question.id] = error.message
        else:
            if answer is not None:
                answers[question.id] = answer
    _refuse(problems)
    shown = visible_questions(definition.questions, definition.conditions, answers)
    shown_ids = {question.id for question in shown}
    _refuse(
        {
            name: "This question is not part of the survey with these answers."
            for name in answers
            if name not in shown_ids
        }
    )
    _refuse({q.id: "Answer this question." for q in shown if q.required and q.id not in answers})
    accepted = Accepted({}, {}, {})
    for question in shown:
        final = answers.get(question.id)
        if final is None:
            continue
        if isinstance(question, FREE_TEXT):
            accepted.text[question.id] = str(final)
        elif isinstance(question, EvidenceReference):
            accepted.files[question.id] = list(final)
        else:
            accepted.structured[question.id] = final
    return accepted
