"""When a question is shown, and the earlier answers its text repeats.

A condition is a small closed tree, never code. Every comparison is false while the question it reads is hidden or
unanswered, so a condition always has an answer. The browser runs the same rules; ``fixtures/logic_vectors.json``
holds both to one behaviour.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from apps.platform.domain.errors import ValidationError
from apps.surveys.domain import limits
from apps.surveys.domain.errors import LogicTooComplexError
from apps.surveys.domain.questions import (
    ACCEPTED,
    DECLINED,
    NOT_APPLICABLE,
    Answer,
    ConsentAcknowledgment,
    DateQuestion,
    LikertScale,
    MultiSelect,
    Numeric,
    Question,
    ShortText,
    SingleSelect,
    choice_labels,
    parse_day,
)

type Operator = Literal[
    "all",
    "any",
    "not",
    "is_answered",
    "is_not_answered",
    "eq",
    "neq",
    "gt",
    "gte",
    "lt",
    "lte",
    "in",
    "not_in",
    "contains_any",
    "contains_all",
]
GROUPS = frozenset({"all", "any", "not"})
PRESENCE = frozenset({"is_answered", "is_not_answered"})
ORDERINGS = frozenset({"gt", "gte", "lt", "lte"})
ONE_VALUE = frozenset({"eq", "neq"}) | ORDERINGS
CONTAINS = frozenset({"contains_any", "contains_all"})
MANY_VALUES = frozenset({"in", "not_in"}) | CONTAINS

# What a condition compares: one value, or the options chosen.
type Signal = str | frozenset[str] | None

_REFERENCE = re.compile(r"\{\{([a-z][a-z0-9_]{0,31})\}\}")
PIPED_KINDS = (SingleSelect, MultiSelect, LikertScale, Numeric, DateQuestion, ShortText)
NOT_ANSWERED = "…"


@dataclass(frozen=True, slots=True, kw_only=True)
class Condition:
    """``all``, ``any`` and ``not`` hold conditions in ``of``. Every other operator reads one ``question``."""

    op: Operator
    of: tuple[Condition, ...] = ()
    question: str = ""
    value: str = ""
    values: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.op in GROUPS:
            if self.question or self.value or self.values or not self.of or (self.op == "not" and len(self.of) != 1):
                raise ValidationError(f"The operator {self.op!r} takes other conditions, and nothing else.")
        elif self.of or not self.question:
            raise ValidationError(f"The operator {self.op!r} reads one question.")
        elif bool(self.value) != (self.op in ONE_VALUE) or bool(self.values) != (self.op in MANY_VALUES):
            raise ValidationError(f"The operator {self.op!r} has the wrong values.")
        elif len(set(self.values)) != len(self.values) or len(self.values) > limits.MAX_OPTIONS:
            raise ValidationError(f"Name each value once, {limits.MAX_OPTIONS} at most.")
        # Each part was held to the same limits when it was made, so this walk is short.
        if self.depth() > limits.MAX_AST_DEPTH or self.size() > limits.MAX_AST_NODES_PER_RULE:
            raise LogicTooComplexError(
                f"A condition has at most {limits.MAX_AST_NODES_PER_RULE} parts, {limits.MAX_AST_DEPTH} levels deep."
            )

    def depth(self) -> int:
        return 1 + max((part.depth() for part in self.of), default=0)

    def size(self) -> int:
        return 1 + sum(part.size() for part in self.of)

    def leaves(self) -> Iterator[Condition]:
        if not self.of:
            yield self
        for part in self.of:
            yield from part.leaves()

    def reads(self) -> set[str]:
        return {leaf.question for leaf in self.leaves()}


@dataclass(frozen=True, slots=True, kw_only=True)
class Rule:
    """Show ``question_id`` only when ``when`` holds. A question without a rule is always shown."""

    question_id: str
    when: Condition


def allowed_operators(question: Question) -> frozenset[str]:
    match question:
        case LikertScale() | Numeric() | DateQuestion():
            return PRESENCE | ONE_VALUE | {"in", "not_in"}
        case SingleSelect() | ConsentAcknowledgment():
            return PRESENCE | {"eq", "neq", "in", "not_in"}
        case MultiSelect():
            return PRESENCE | CONTAINS
        case _:
            return PRESENCE


def takes_value(question: Question, op: str, value: str) -> bool:
    """Whether ``value`` is something the question could be compared with."""
    match question:
        case SingleSelect() | MultiSelect():
            return value in choice_labels(question.options)
        case LikertScale():
            return value in question.points and not (value == NOT_APPLICABLE and op in ORDERINGS)
        case Numeric():
            return question.parse(value) is not None
        case DateQuestion():
            return parse_day(value) is not None
        case ConsentAcknowledgment():
            return value in (ACCEPTED, DECLINED)
        case _:
            return False


def signal(question: Question, answer: Answer | None) -> Signal:
    if answer is None:
        return None
    if isinstance(answer, str):
        return answer
    if isinstance(answer, list):
        return frozenset(answer) if isinstance(question, MultiSelect) else ACCEPTED
    if isinstance(question, ConsentAcknowledgment):
        return ACCEPTED if answer.get("accepted") is True else DECLINED
    return ACCEPTED


def _compare(op: str, found: str, value: str, question: Question) -> bool:
    if op in ORDERINGS and NOT_APPLICABLE in (found, value):
        return False
    # Days written as YYYY-MM-DD sort in order as text. Numbers do not, and 1.50 is 1.5.
    left: Decimal | str = found
    right: Decimal | str = value
    if isinstance(question, LikertScale | Numeric) and NOT_APPLICABLE not in (found, value):
        left, right = Decimal(found), Decimal(value)
    match op:
        case "eq" | "in":
            return left == right
        case "neq" | "not_in":
            return left != right
        case "gt":
            return left > right  # type: ignore[operator]
        case "gte":
            return left >= right  # type: ignore[operator]
        case "lt":
            return left < right  # type: ignore[operator]
        case _:
            return left <= right  # type: ignore[operator]


def leaf_holds(leaf: Condition, question: Question, found: Signal) -> bool:
    if leaf.op == "is_not_answered":
        return found is None
    if found is None:
        return False
    if leaf.op == "is_answered":
        return True
    if isinstance(found, frozenset):
        wanted = set(leaf.values)
        return bool(wanted & found) if leaf.op == "contains_any" else wanted <= found
    if leaf.op == "in":
        return any(_compare("in", found, value, question) for value in leaf.values)
    if leaf.op == "not_in":
        return all(_compare("not_in", found, value, question) for value in leaf.values)
    return _compare(leaf.op, found, leaf.value, question)


def combine(op: str, parts: Iterable[bool | None]) -> bool | None:
    """The result of a group, or None while the parts known so far leave it open."""
    if op == "not":
        only = next(iter(parts))
        return None if only is None else not only
    deciding = op == "any"
    is_open = False
    for part in parts:
        if part is deciding:
            return deciding
        is_open = is_open or part is None
    return None if is_open else not deciding


def holds(condition: Condition, leaf: Callable[[Condition], bool | None]) -> bool | None:
    if condition.op in GROUPS:
        return combine(condition.op, (holds(part, leaf) for part in condition.of))
    return leaf(condition)


def visible_questions(
    questions: Sequence[Question], rules: Mapping[str, Condition], answers: Mapping[str, Answer]
) -> list[Question]:
    """The questions someone with these answers is shown. An answer to a hidden question counts as no answer."""
    known: dict[str, tuple[Question, Signal]] = {}

    def leaf(condition: Condition) -> bool:
        found = known.get(condition.question)
        if found is None:
            return condition.op == "is_not_answered"
        return leaf_holds(condition, *found)

    shown: list[Question] = []
    for question in questions:
        rule = rules.get(question.id)
        if rule is None or holds(rule, leaf):
            shown.append(question)
            known[question.id] = question, signal(question, answers.get(question.id))
    return shown


def references(text: str) -> list[str]:
    return _REFERENCE.findall(text)


def has_stray_braces(text: str) -> bool:
    rest = _REFERENCE.sub("", text)
    return "{{" in rest or "}}" in rest


def spoken(question: Question, answer: Answer | None) -> str:
    """An answer as the text of a later question repeats it."""
    if answer is None:
        return NOT_ANSWERED
    match question:
        case SingleSelect():
            return choice_labels(question.options).get(str(answer), NOT_ANSWERED)
        case MultiSelect():
            return ", ".join(option.label for option in question.options if option.id in answer) or NOT_ANSWERED
        case LikertScale():
            return "Not applicable" if answer == NOT_APPLICABLE else str(answer)
        case Numeric():
            return f"{answer} {question.unit}".strip()
        case DateQuestion() | ShortText():
            return str(answer)
        case _:
            return NOT_ANSWERED


def pipe(text: str, shown: Sequence[Question], answers: Mapping[str, Answer]) -> str:
    """``text`` with each reference replaced once, so an answer that looks like a reference stays as typed."""
    by_id = {question.id: question for question in shown}

    def replace(match: re.Match[str]) -> str:
        question = by_id.get(match[1])
        return NOT_ANSWERED if question is None else spoken(question, answers.get(question.id))

    return _REFERENCE.sub(replace, text)
