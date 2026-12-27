"""Figures for a whole campaign, with every count left out that would tell about a few people.

An anonymous campaign also leaves out what would tell the answer that everybody gave: whoever knows that someone took
part would know what they said. It looks the same as any other figure left out."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from apps.publications.domain.disclosure import TooComplexError, revealing_combination
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.errors import ResultsWithheldError
from apps.surveys.domain.logic import PRESENCE, visible_questions
from apps.surveys.domain.questions import (
    ACCEPTED,
    DECLINED,
    NOT_APPLICABLE,
    Answer,
    ConsentAcknowledgment,
    LikertScale,
    MatrixGrid,
    MultiSelect,
    Numeric,
    Question,
    SingleSelect,
)

COUNT_STEP = 5
_LIKERT_DIGITS = 2

type Group = frozenset[str]


@dataclass(frozen=True, slots=True)
class Cell:
    """How many chose one option. ``count`` is None when it is withheld."""

    option_id: str
    label: str
    count: int | None
    # Set only for a grid, whose cells are one row's column each.
    row_id: str = ""
    row_label: str = ""


@dataclass(frozen=True, slots=True)
class QuestionResult:
    question: Question
    answered: int | None
    cells: tuple[Cell, ...]
    mean: str | None

    @property
    def is_partial(self) -> bool:
        return self.answered is None or any(cell.count is None for cell in self.cells)


def rounded_count(count: int) -> str:
    """A count while answers still come in, too coarse to show when any one person answered."""
    if count < COUNT_STEP:
        return f"<{COUNT_STEP}"
    start = count - count % COUNT_STEP
    return f"{start}-{start + COUNT_STEP - 1}"


def _options(question: Question) -> list[tuple[str, str, str, str]]:
    """Each cell of a question's figures: option id and label, then row id and label."""
    match question:
        case SingleSelect() | MultiSelect():
            return [(option.id, option.label, "", "") for option in question.options]
        case LikertScale():
            return [
                (point, "Not applicable" if point == NOT_APPLICABLE else point, "", "") for point in question.points
            ]
        case MatrixGrid():
            return [(c.id, c.label, row.id, row.label) for row in question.rows for c in question.columns]
        case ConsentAcknowledgment():
            return [(ACCEPTED, "Accepted", "", ""), (DECLINED, "Declined", "", "")]
        case _:
            return []


def _chose(answer: Answer, option_id: str, row_id: str) -> bool:
    if isinstance(answer, dict):
        if row_id:
            return answer.get(row_id) == option_id
        return answer.get("accepted") is (option_id == ACCEPTED)
    return option_id in answer if isinstance(answer, list) else answer == option_id


def _withheld(known: Sequence[Group], wanted: Sequence[Group], limit: int) -> set[int]:
    """Which of ``wanted`` to leave out, so that nothing given out, added or subtracted, rests on a few people."""
    left_out: set[int] = set()
    while True:
        offered = [index for index in range(len(wanted)) if index not in left_out]
        try:
            revealing = revealing_combination([*known, *(wanted[index] for index in offered)], limit)
        except TooComplexError:
            return set(range(len(wanted)))
        if revealing is None:
            return left_out
        blamed = [offered[index - len(known)] for index in revealing if index >= len(known)]
        if not blamed:
            return set(range(len(wanted)))
        left_out.add(min(blamed, key=lambda index: (len(wanted[index]), index)))


def _parts(options: Sequence[tuple[str, str, str, str]]) -> list[list[int]]:
    """Places in the list of groups, where the first counts all answers, of the cells that share the same people: a
    whole question, or one row of a grid."""
    rows = dict.fromkeys(row_id for _, _, row_id, _ in options)
    return [[at for at, option in enumerate(options, start=1) if option[2] == row_id] for row_id in rows]


def _is_a_formality(question: Question) -> bool:
    """A statement everybody has to accept, whose figures tell nothing about anyone."""
    return isinstance(question, ConsentAcknowledgment) and question.must_accept


def _everyone_in(part: Sequence[int], groups: Sequence[Group]) -> Group:
    return frozenset[str]().union(*(groups[at] for at in part))


def _nearly_all_agree(question: Question, given: Mapping[str, Answer], groups: Sequence[Group], limit: int) -> bool:
    """Whether all, or all but a few, gave one answer. The few count too: one who differed would know the rest."""
    if _is_a_formality(question):
        return False
    if len(groups) == 1:
        commonest = max(Counter(str(answer) for answer in given.values()).values(), default=0)
        return commonest > len(given) - limit
    parts = [(part, len(_everyone_in(part, groups))) for part in _parts(_options(question))]
    return any(len(groups[at]) > max(asked - limit, 0) for part, asked in parts for at in part)


def _hiding_agreement(question: Question, groups: Sequence[Group], left_out: set[int]) -> set[int]:
    """The options everybody chose, with those that would give one back.

    Beside a count left out, a zero says that the people are all somewhere else. Where several options can be chosen,
    counts too low to cover everybody's choices say how many must have chosen the rest."""
    hidden: set[int] = set()
    if _is_a_formality(question):
        return hidden
    for part in _parts(_options(question)):
        everyone = _everyone_in(part, groups)
        gone = {at for at in part if at in left_out or (everyone and groups[at] == everyone)}
        given = sum(len(groups[at]) for at in part if at not in gone)
        whole = isinstance(question, MultiSelect) and given < question.min_selected * len(groups[0])
        hidden |= {at for at in part if gone and (whole or at in gone or not groups[at])}
    return hidden


def _mean(question: Question, answers: Sequence[Answer], limit: int) -> str | None:
    if not isinstance(question, LikertScale | Numeric):
        return None
    numbers = [Decimal(str(answer)) for answer in answers if answer != NOT_APPLICABLE]
    if len(numbers) < limit or not numbers:
        return None
    digits = _LIKERT_DIGITS if isinstance(question, LikertScale) else question.scale + 1
    mean = sum(numbers, Decimal(0)) / len(numbers)
    return str(mean.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))


def _shown_to(definition: Definition, people: Mapping[str, Mapping[str, Answer]]) -> dict[str, set[str]]:
    """The people each question was shown to. Whoever answered one was shown it, whatever is kept of the rest."""
    shown: dict[str, set[str]] = {question.id: set() for question in definition.questions}
    for person, answers in people.items():
        for question in visible_questions(definition.questions, definition.conditions, answers):
            shown[question.id].add(person)
        for name in answers.keys() & shown.keys():
            shown[name].add(person)
    return shown


def summarize(
    definition: Definition, responses: Sequence[Mapping[str, Answer]], limit: int, *, anonymous: bool
) -> list[QuestionResult]:
    """Figures for each question. ``responses`` holds the structured answers of each person, in any order."""
    if len(responses) < max(limit, 1):
        raise ResultsWithheldError(f"Results are given out once {limit} people have answered.")
    people = {str(index): response for index, response in enumerate(responses)}
    everyone = frozenset(people)
    # The groups behind the counts given out for each question.
    released: dict[str, list[Group]] = {}
    leads_to: dict[str, frozenset[str]] = {}
    # The people asked each question that none of them skipped, where that count is given out.
    asked: dict[str, Group] = {}
    # The questions whose follow-ups would tell what everybody answered, by how many were asked.
    telling: set[str] = set()
    # The questions whose answers, and not only whether they were answered, decide who is asked each question.
    decided_by: dict[str, set[str]] = {}
    # The questions so far that are tied to each other by their conditions.
    families: dict[str, set[str]] = {}
    conditions = definition.conditions
    shown = {name: frozenset(asked_of) for name, asked_of in _shown_to(definition, people).items()}
    results: list[QuestionResult] = []
    for question in definition.questions:
        given = {person: answers[question.id] for person, answers in people.items() if question.id in answers}
        options = _options(question)
        answered = frozenset(given)
        groups = [
            answered,
            *(
                frozenset(person for person, answer in given.items() if _chose(answer, option_id, row_id))
                for option_id, _, row_id, _ in options
            ),
        ]
        read = conditions[question.id].reads() if question.id in conditions else set()
        above = read.union(*(leads_to.get(name, frozenset()) for name in read))
        leads_to[question.id] = frozenset(above)
        leaves = list(conditions[question.id].leaves()) if question.id in conditions else []
        decided_by[question.id] = {leaf.question for leaf in leaves if leaf.op not in PRESENCE}.union(
            *(decided_by.get(name, set()) for name in read)
        )
        family = {question.id}.union(*(families[name] for name in read if name in families))
        families.update(dict.fromkeys(family, family))
        # Who sees a question follows from the answers its condition reads, and theirs from the ones before. A question
        # that nobody skipped counts exactly the people its condition holds for, so it weighs on the whole family.
        known = [everyone]
        known += [group for name in sorted(above) for group in released.get(name, [])]
        known += [asked[name] for name in sorted(family - above) if name in asked]
        left_out = _withheld(known, groups, limit)
        # Another question that everyone here had to answer can give out how many were asked, which with these figures
        # would count the ones who skipped this.
        kept = [index for index in range(len(groups)) if index not in left_out]
        left_out |= {kept[index] for index in _withheld([shown[question.id]], [groups[at] for at in kept], limit)}
        if anonymous:
            left_out |= _hiding_agreement(question, groups, left_out)
            # One option of several can be everybody's while the counts of the others are given, so there a follow-up
            # left out must not say which of the hidden counts are that high.
            if _nearly_all_agree(question, given, groups, limit) or (left_out and isinstance(question, MultiSelect)):
                telling.add(question.id)
            if above and (not given or telling & decided_by[question.id]):
                left_out = set(range(len(groups)))
        released[question.id] = [group for index, group in enumerate(groups) if index not in left_out]
        if answered == shown[question.id] and 0 not in left_out:
            asked[question.id] = answered
        cells = tuple(
            Cell(option_id, label, None if index in left_out else len(groups[index]), row_id, row_label)
            for index, (option_id, label, row_id, row_label) in enumerate(options, start=1)
        )
        gives_mean = not left_out and question.id not in telling
        results.append(
            QuestionResult(
                question,
                None if 0 in left_out else len(answered),
                cells,
                # A mean is one more sum over the same counts, and would give back the ones left out.
                _mean(question, list(given.values()), limit) if gives_mean else None,
            )
        )
    return results
