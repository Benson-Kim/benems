"""Proof, before a survey is published, that its conditions can work.

First the shape: every reference names an earlier question, no question depends on itself, and each comparison suits
the question it reads. Then the meaning: every question can be reached by some set of answers, and an answer that is
repeated in a later question's text is always there when that question is shown.

The second part tries answers, so it is bounded. Each question a condition depends on is reduced to the few answers
that the conditions tell apart, and the search gives up with an error rather than run long.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import product
from typing import Literal

from apps.surveys.domain import limits
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.errors import InvalidLogicError, LogicTooComplexError
from apps.surveys.domain.figures import figure, fixed_texts, mentions
from apps.surveys.domain.logic import (
    CONTAINS,
    GROUPS,
    PIPED_KINDS,
    Condition,
    Signal,
    allowed_operators,
    combine,
    has_stray_braces,
    leaf_holds,
    references,
    takes_value,
)
from apps.surveys.domain.questions import (
    ACCEPTED,
    DECLINED,
    ConsentAcknowledgment,
    DateQuestion,
    LikertScale,
    MultiSelect,
    Numeric,
    Question,
    SingleSelect,
)

type ProblemCode = Literal[
    "no_questions",
    "unknown_question",
    "operator_not_allowed",
    "value_not_allowed",
    "cycle",
    "not_earlier",
    "answer_cannot_be_repeated",
    "stray_braces",
    "unknown_figure",
    "figure_not_allowed",
    "never_shown",
    "repeated_answer_may_be_hidden",
]


@dataclass(frozen=True, slots=True)
class Problem:
    code: ProblemCode
    question_id: str
    message: str


class _Budget:
    """Counts the work of one proof, and of all the proofs together."""

    def __init__(self) -> None:
        self._total = 0
        self._this = 0
        self._question = ""

    def begin(self, question_id: str) -> None:
        self._this, self._question = 0, question_id

    def step(self, amount: int = 1) -> None:
        self._this += amount
        self._total += amount
        if self._this > limits.MAX_SOLVER_STEPS or self._total > limits.MAX_TOTAL_SOLVER_STEPS:
            raise LogicTooComplexError(details={"question": self._question})


def _condition_problems(definition: Definition, target: str, condition: Condition) -> Iterator[Problem]:
    for leaf in condition.leaves():
        question = definition.question(leaf.question)
        if question is None:
            yield Problem("unknown_question", target, f"The condition reads {leaf.question!r}, which is not there.")
        elif leaf.op not in allowed_operators(question):
            yield Problem("operator_not_allowed", target, f"{leaf.op!r} cannot be used with {leaf.question!r}.")
        else:
            for value in (leaf.value, *leaf.values):
                if value and not takes_value(question, leaf.op, value):
                    yield Problem("value_not_allowed", target, f"{leaf.question!r} cannot be compared with this value.")
                    break


def _text_problems(definition: Definition, question: Question) -> Iterator[Problem]:
    for text in (question.label, question.help_text):
        if has_stray_braces(text):
            yield Problem("stray_braces", question.id, "Repeat an answer by writing {{question_id}}, without spaces.")
        for name in references(text):
            repeated = definition.question(name)
            if repeated is None:
                yield Problem("unknown_question", question.id, f"The text repeats {name!r}, which is not there.")
            elif not isinstance(repeated, PIPED_KINDS):
                yield Problem("answer_cannot_be_repeated", question.id, f"The answer to {name!r} cannot be repeated.")


def _titles(definition: Definition) -> list[str]:
    return [definition.title, *(step.title for step in definition.steps)]


def _opening_problems(definition: Definition) -> Iterator[Problem]:
    titles = _titles(definition)
    if any("{{" in text or "}}" in text for text in (*titles, *definition.introduction_lines)):
        message = "Titles and the introduction cannot repeat an answer. A figure takes single braces."
        yield Problem("stray_braces", "", message)


def _figure_problems(definition: Definition) -> Iterator[Problem]:
    texts = [
        ("", definition.introduction_lines, _titles(definition)),
        *(
            (question.id, [question.label, question.help_text], fixed_texts(question))
            for question in definition.questions
        ),
    ]
    for question_id, open_texts, fixed in texts:
        for name in mentions(*open_texts):
            if figure(name) is None:
                message = f"The system has no figure “{{{name}}}”. Choose one from the list, or leave out the braces."
                yield Problem("unknown_figure", question_id, message)
        for name in mentions(*fixed):
            if figure(name) is not None:
                message = f"“{{{name}}}” is filled in only in the introduction, a question and its help."
                yield Problem("figure_not_allowed", question_id, message)


def repeated_in(question: Question) -> list[str]:
    return list(dict.fromkeys(references(question.label) + references(question.help_text)))


def dependencies(definition: Definition) -> dict[str, set[str]]:
    """The questions each question reads, in its condition or its text."""
    conditions = definition.conditions
    return {
        question.id: {
            name
            for name in (*conditions[question.id].reads(), *repeated_in(question))
            if definition.question(name) is not None
        }
        if question.id in conditions
        else {name for name in repeated_in(question) if definition.question(name) is not None}
        for question in definition.questions
    }


def _order_problems(definition: Definition, reads: Mapping[str, set[str]]) -> Iterator[Problem]:
    """Take away questions that wait for nothing until none is left. What cannot be taken away waits for itself."""
    waiting = {name: set(needs) for name, needs in reads.items()}
    readers: defaultdict[str, list[str]] = defaultdict(list)
    for name, needs in reads.items():
        for need in needs:
            readers[need].append(name)
    ready = [name for name, needs in waiting.items() if not needs]
    while ready:
        name = ready.pop()
        del waiting[name]
        for reader in readers[name]:
            waiting[reader].discard(name)
            if not waiting[reader]:
                ready.append(reader)
    position = {question.id: index for index, question in enumerate(definition.questions)}
    for name, needs in reads.items():
        if name in waiting:
            yield Problem("cycle", name, "This question depends on itself, directly or through others.")
        elif any(position[need] >= position[name] for need in needs):
            yield Problem("not_earlier", name, "A question can only depend on questions before it.")


def _multi_select_signals(question: MultiSelect, leaves: Sequence[Condition], budget: _Budget) -> Iterator[Signal]:
    """One choice of options for every way the conditions could turn out.

    Options that the same comparisons name cannot be told apart beyond none, some or all of them.
    """
    named: defaultdict[tuple[int, ...], list[str]] = defaultdict(list)
    for option in question.options:
        if option.id not in question.exclusive:
            named[tuple(i for i, leaf in enumerate(leaves) if option.id in leaf.values)].append(option.id)
    spare = named.pop((), [])
    groups = list(named.values())
    for amounts in product(*(("all", "none", "some") if len(group) > 1 else ("all", "none") for group in groups)):
        budget.step(1 + len(groups))
        chosen: list[str] = []
        fillers: list[str] = []
        for group, amount in zip(groups, amounts, strict=True):
            if amount == "all":
                chosen += group
            elif amount == "some":
                chosen.append(group[0])
                fillers += group[1:-1]
        missing = max(question.min_selected - len(chosen), 0)
        if len(chosen) <= question.most and missing <= len(fillers) + len(spare):
            yield frozenset(chosen + (fillers + spare)[:missing])
    unnamed_seen = False
    for option_id in question.exclusive:
        is_named = any(option_id in leaf.values for leaf in leaves)
        if is_named or not unnamed_seen:
            budget.step()
            yield frozenset({option_id})
        unnamed_seen = unnamed_seen or not is_named


def _number_signals(question: Numeric, values: set[str]) -> Iterator[Signal]:
    least, most = Decimal(question.min_value), Decimal(question.max_value)
    points = {least, most}
    for value in values:
        point = Decimal(value)
        points |= {point - question.step, point, point + question.step}
    yield from (question.written(point) for point in sorted(points) if least <= point <= most)


def _day_signals(question: DateQuestion, values: set[str]) -> Iterator[Signal]:
    """A limit that moves with the day of answering rules nothing out here."""
    first = date.fromisoformat(question.earliest.on) if question.earliest and question.earliest.on else date.min
    last = date.fromisoformat(question.latest.on) if question.latest and question.latest.on else date.max
    points = {first, last}
    for value in values:
        point = date.fromisoformat(value)
        points.add(point)
        points |= {point - timedelta(days=1)} if point > date.min else set()
        points |= {point + timedelta(days=1)} if point < date.max else set()
    yield from (point.isoformat() for point in sorted(points) if first <= point <= last)


def _signals(question: Question, leaves: Sequence[Condition], budget: _Budget) -> Iterator[Signal]:
    """Answers to ``question`` that cover every way ``leaves``, the comparisons that read it, could turn out."""
    values = {value for leaf in leaves for value in (leaf.value, *leaf.values) if value}
    match question:
        case SingleSelect():
            yield from (option.id for option in question.options if option.id in values)
            yield from [option.id for option in question.options if option.id not in values][:1]
        case MultiSelect():
            yield from _multi_select_signals(question, [leaf for leaf in leaves if leaf.op in CONTAINS], budget)
        case LikertScale():
            yield from question.points
        case Numeric():
            yield from _number_signals(question, values)
        case DateQuestion():
            yield from _day_signals(question, values)
        case ConsentAcknowledgment():
            yield ACCEPTED
            if not question.must_accept:
                yield DECLINED
        case _:
            yield ACCEPTED


_HIDDEN = object()


class _Search:
    """Looks for answers under which ``goal`` holds, giving answers to the questions it depends on, in order."""

    def __init__(self, definition: Definition, involved: Sequence[Question], budget: _Budget, *, sent: bool) -> None:
        self._conditions = definition.conditions
        self._questions = {question.id: question for question in involved}
        self._order = involved
        self._budget = budget
        # Whether only surveys that could be sent count, where every required question is answered.
        self._sent = sent
        self._known: dict[str, Signal | object] = {}
        self._leaves: defaultdict[str, list[Condition]] = defaultdict(list)

    def _collect(self, *conditions: Condition) -> None:
        for condition in conditions:
            for leaf in condition.leaves():
                self._leaves[leaf.question].append(leaf)

    def _holds(self, condition: Condition) -> bool | None:
        self._budget.step()
        if condition.op in GROUPS:
            return combine(condition.op, (self._holds(part) for part in condition.of))
        if condition.question not in self._known:
            return None
        found = self._known[condition.question]
        if found is _HIDDEN:
            return condition.op == "is_not_answered"
        return leaf_holds(condition, self._questions[condition.question], found)  # type: ignore[arg-type]

    def _shown(self, question_id: str) -> bool | None:
        condition = self._conditions.get(question_id)
        return True if condition is None else self._holds(condition)

    def _goal(self, target: str, hidden: str) -> bool | None:
        shown = self._shown(target)
        if shown is False or not hidden:
            return shown
        other = self._shown(hidden)
        if other is None:
            return None
        return False if other else shown

    def _candidates(self, question: Question) -> Iterator[Signal | object]:
        if not self._shown(question.id):
            yield _HIDDEN
            return
        yield from _signals(question, self._leaves[question.id], self._budget)
        if not (question.required and self._sent):
            yield None

    def _try(self, index: int, target: str, hidden: str) -> bool:
        goal = self._goal(target, hidden)
        if goal is not None:
            return goal
        question = self._order[index]
        for candidate in self._candidates(question):
            self._known[question.id] = candidate
            if self._try(index + 1, target, hidden):
                return True
        self._known.pop(question.id, None)
        return False

    def can_show(self, target: str, *, while_hidden: str = "") -> bool:
        names = [*self._questions, target, *([while_hidden] if while_hidden else [])]
        self._collect(*(self._conditions[name] for name in dict.fromkeys(names) if name in self._conditions))
        return self._try(0, target, while_hidden)


def _depends_on(definition: Definition, *question_ids: str) -> list[Question]:
    """Every question that decides whether these are shown, in the order they are asked."""
    conditions = definition.conditions
    found: set[str] = set()
    waiting = [name for name in question_ids if name in conditions]
    while waiting:
        for name in conditions[waiting.pop()].reads() - found:
            found.add(name)
            if name in conditions:
                waiting.append(name)
    return [question for question in definition.questions if question.id in found]


def _refuse_wide(involved: Sequence[Question], question_id: str) -> None:
    if len(involved) > limits.MAX_BACKWARD_CLOSURE_VARS:
        raise LogicTooComplexError(
            f"Whether a question is shown may depend on {limits.MAX_BACKWARD_CLOSURE_VARS} others at most.",
            details={"question": question_id},
        )


def _reach_problems(definition: Definition) -> Iterator[Problem]:
    budget = _Budget()
    conditions = definition.conditions
    for question in definition.questions:
        condition = conditions.get(question.id)
        if condition is not None:
            if len(condition.reads()) > limits.MAX_DISTINCT_UPSTREAM_VARS_PER_RULE:
                raise LogicTooComplexError(
                    f"One condition reads {limits.MAX_DISTINCT_UPSTREAM_VARS_PER_RULE} questions at most.",
                    details={"question": question.id},
                )
            involved = _depends_on(definition, question.id)
            _refuse_wide(involved, question.id)
            budget.begin(question.id)
            if not _Search(definition, involved, budget, sent=True).can_show(question.id):
                yield Problem("never_shown", question.id, "No set of answers leads to this question.")
        for name in repeated_in(question):
            if name not in conditions or conditions[name] == condition:
                continue
            involved = _depends_on(definition, question.id, name)
            _refuse_wide(involved, question.id)
            budget.begin(question.id)
            if _Search(definition, involved, budget, sent=False).can_show(question.id, while_hidden=name):
                yield Problem(
                    "repeated_answer_may_be_hidden",
                    question.id,
                    f"The text repeats the answer to {name!r}, which may be hidden when this question is shown.",
                )


def problems_of(definition: Definition) -> tuple[Problem, ...]:
    """What stops ``definition`` from being published. Raises ``LogicTooComplexError`` if that cannot be settled."""
    if not definition.questions:
        return (Problem("no_questions", "", "Add a question first."),)
    found: list[Problem] = []
    for name, condition in definition.conditions.items():
        if definition.question(name) is None:
            found.append(Problem("unknown_question", name, f"A condition is set on {name!r}, which is not there."))
        found += _condition_problems(definition, name, condition)
    found += _opening_problems(definition)
    for question in definition.questions:
        found += _text_problems(definition, question)
    found += _figure_problems(definition)
    found += _order_problems(definition, dependencies(definition))
    return tuple(found) or tuple(_reach_problems(definition))


def require_sound(definition: Definition) -> None:
    found = problems_of(definition)
    if found:
        raise InvalidLogicError(
            details={
                "problems": [
                    {"code": problem.code, "question_id": problem.question_id, "message": problem.message}
                    for problem in found
                ]
            }
        )
