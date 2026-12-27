"""What the figures of an anonymous campaign tell when everybody gave one answer: nothing that says so."""

from __future__ import annotations

import itertools
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from apps.surveys.domain.definition import Definition
from apps.surveys.domain.logic import visible_questions
from apps.surveys.domain.questions import Answer, Question
from apps.surveys.domain.results import summarize
from tests.surveys.support import choice, definition, options, shown_when

type Answers = dict[str, Any]
type Figures = tuple[tuple[int | None, tuple[int | None, ...], str | None], ...]

SEVERAL = {"kind": "multi_select", "id": "a", "label": "Which?", "options": options("x", "y", "z")}
SCALE = {"kind": "likert_scale", "id": "a", "label": "How well?", "max_value": 3}
NUMBER = {"kind": "numeric", "id": "a", "label": "How many?", "min_value": "0", "max_value": "2"}
GRID = {
    "kind": "matrix_grid",
    "id": "a",
    "label": "How is each?",
    "rows": options("r", "s"),
    "columns": options("x", "y"),
}
CONSENT = {
    "kind": "consent_acknowledgment",
    "id": "a",
    "label": "Do you agree?",
    "statement_text": "We may write to you.",
    "policy_version": "1",
}
GATE = choice("a", "x", "y")
FOLLOW_UP = [GATE, choice("b", "x", "y")]
LEADS_ON = [shown_when("b", "a", "x")]


def figures_of(
    content: Definition, responses: Sequence[Mapping[str, Any]], limit: int = 5, *, anonymous: bool = True
) -> Figures:
    found = summarize(content, responses, limit, anonymous=anonymous)
    return tuple((one.answered, tuple(cell.count for cell in one.cells), one.mean) for one in found)


@pytest.mark.parametrize(
    ("question", "answer", "cells"),
    [
        (choice("a", "x", "y", "z"), "x", 3),
        (SEVERAL, ["x"], 3),
        (SCALE, "2", 3),
        (CONSENT | {"must_accept": False}, {"accepted": False, "statement_sha256": ""}, 2),
    ],
)
def test_what_everybody_answered_is_not_told(question: Answers, answer: Answer, cells: int) -> None:
    [found] = figures_of(definition(question), [{"a": answer}] * 12)
    assert found == (12, (None,) * cells, None)


def test_an_option_everybody_chose_among_several_is_not_told() -> None:
    [(answered, cells, _)] = figures_of(definition(SEVERAL), [{"a": ["x", "y"]}] * 6 + [{"a": ["x", "z"]}] * 6)
    assert (answered, cells) == (12, (None, 6, 6))


def test_a_grid_row_answered_alike_is_not_told_beside_one_that_is() -> None:
    mixed = [{"a": {"r": "x", "s": column}} for column in "xy" for _ in range(6)]
    assert figures_of(definition(GRID), mixed) == ((12, (None, None, 6, 6), None),)


def test_a_mean_tells_neither_that_everybody_agreed_nor_that_nearly_all_did() -> None:
    content = definition(NUMBER)
    for others in (0, 1, 4):
        responses = [{"a": "2"}] * (12 - others) + [{"a": "0"}] * others
        assert figures_of(content, responses) == ((12, (), None),), others
    assert figures_of(content, [{"a": "2"}] * 7 + [{"a": "0"}] * 5) == ((12, (), "1.2"),)


@pytest.mark.parametrize("answer", ["x", "y"])
def test_a_follow_up_does_not_tell_that_everybody_or_nobody_was_led_to_it(answer: str) -> None:
    then = [{"b": "x"}, {"b": "y"}] if answer == "x" else [{}]
    responses = [{"a": answer, **then[index % len(then)]} for index in range(12)]
    figures = figures_of(definition(*FOLLOW_UP, rules=LEADS_ON), responses)
    assert figures == ((12, (None, None), None), (None, (None, None), None))


def test_answers_that_differ_enough_are_told() -> None:
    responses = [{"a": "x", "b": "x"}] * 5 + [{"a": "x", "b": "y"}] * 5 + [{"a": "y"}] * 8
    figures = figures_of(definition(*FOLLOW_UP, rules=LEADS_ON), responses)
    assert figures == ((18, (10, 8), None), (10, (5, 5), None))


def test_a_statement_everybody_has_to_accept_is_told() -> None:
    accepted = {"accepted": True, "statement_sha256": ""}
    assert figures_of(definition(CONSENT), [{"a": accepted}] * 6) == ((6, (6, 0), None),)


def test_a_campaign_with_names_tells_what_everybody_answered() -> None:
    assert figures_of(definition(GATE), [{"a": "x"}] * 12, anonymous=False) == ((12, (12, 0), None),)
    assert figures_of(definition(NUMBER), [{"a": "2"}] * 12, anonymous=False) == ((12, (), "2.0"),)


# --- Every set of answers a small survey can have ---------------------------------------------------


def _possible(question: Question) -> list[Any]:
    given: list[Any]
    if question.kind == "multi_select":
        ids = [option.id for option in question.options]
        sizes = range(question.min_selected, question.most + 1)
        given = [list(chosen) for size in sizes for chosen in itertools.combinations(ids, size)]
    elif question.kind == "single_select":
        given = [option.id for option in question.options]
    elif question.kind == "matrix_grid":
        names = [row.id for row in question.rows]
        columns = [column.id for column in question.columns]
        given = [dict(zip(names, picked, strict=True)) for picked in itertools.product(columns, repeat=len(names))]
    else:
        given = [str(number) for number in range(3)]
    return given if question.required else [*given, None]


def _people(content: Definition) -> list[Answers]:
    """Every way one person can answer."""
    found: list[Answers] = [{}]
    for question in content.questions:
        longer: list[Answers] = []
        for answers in found:
            if question in visible_questions(content.questions, content.conditions, answers):
                longer += [answers | ({} if one is None else {question.id: one}) for one in _possible(question)]
            else:
                longer.append(answers)
        found = longer
    return found


def _shared(responses: Sequence[Answers]) -> set[tuple[str, ...]]:
    """What everybody who answered a question said."""
    found: set[tuple[str, ...]] = set()
    for name in {name for answers in responses for name in answers}:
        given: list[set[tuple[str, ...]]] = [
            {(name, *item) for item in one.items()}
            if isinstance(one := answers[name], dict)
            else {(name, part) for part in (one if isinstance(one, list) else [one])}
            for answers in responses
            if name in answers
        ]
        found |= set.intersection(*given)
    return found


@pytest.mark.parametrize(
    "content",
    [
        definition(choice("a", "x", "y", "z")),
        definition(GATE | {"required": False}),
        definition(SEVERAL),
        definition(SEVERAL | {"min_selected": 2}),
        definition(SEVERAL | {"max_selected": 2, "exclusive": ["z"]}),
        definition(NUMBER),
        definition(GRID),
        definition(*FOLLOW_UP, rules=LEADS_ON),
        definition(GATE, choice("b", "x", "y", required=False), rules=LEADS_ON),
        definition(*FOLLOW_UP, choice("c", "x", "y"), rules=[*LEADS_ON, shown_when("c", "a", "y")]),
        definition(*FOLLOW_UP, choice("c", "x", "y"), rules=[*LEADS_ON, shown_when("c", "b", "x")]),
        definition(
            SEVERAL | {"options": options("x", "y")},
            choice("b", "x", "y"),
            rules=[{"question_id": "b", "when": {"op": "contains_any", "question": "a", "values": ["y"]}}],
        ),
        definition(
            NUMBER,
            choice("b", "x", "y"),
            rules=[{"question_id": "b", "when": {"op": "gte", "question": "a", "value": "2"}}],
        ),
    ],
)
def test_no_figures_prove_that_everybody_agreed(content: Definition) -> None:
    """Figures give nothing away while some other set of answers, without that agreement, has the same ones."""
    proven: defaultdict[Figures, set[tuple[str, ...]] | None] = defaultdict(lambda: None)
    for responses in itertools.combinations_with_replacement(_people(content), 5):
        figures = figures_of(content, responses, limit=2)
        before = proven[figures]
        proven[figures] = _shared(responses) if before is None else before & _shared(responses)
    assert len(proven) > 1 or content.question("a").min_selected == 2  # type: ignore[union-attr]
    assert not any(proven.values())
