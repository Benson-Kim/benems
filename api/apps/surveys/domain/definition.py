"""One version of a survey: its questions in order, and when each is shown."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field

from apps.platform.domain.errors import ValidationError
from apps.surveys.domain import limits
from apps.surveys.domain.errors import LogicTooComplexError
from apps.surveys.domain.logic import Condition, Rule, references
from apps.surveys.domain.questions import FREE_TEXT, EvidenceReference, Question
from apps.surveys.domain.rich_text import RichText
from apps.surveys.domain.text import clean_label


@dataclass(frozen=True, slots=True, kw_only=True)
class Step:
    """Questions shown together, from the one named here up to where the next step starts."""

    title: str
    first_question: str

    def __post_init__(self) -> None:
        title = clean_label(self.title, what="The title of a step", longest=limits.MAX_STEP_TITLE)
        object.__setattr__(self, "title", title)


@dataclass(frozen=True, slots=True, kw_only=True)
class Definition:
    """Well formed, but its conditions may still be unsound: an author may save half-finished work."""

    title: str
    # Plain text is shown as it was typed.
    introduction: str | RichText = ""
    questions: tuple[Question, ...] = ()
    rules: tuple[Rule, ...] = ()
    # None: every question is on one page.
    steps: tuple[Step, ...] = ()
    _by_id: Mapping[str, Question] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        put = object.__setattr__
        put(self, "title", clean_label(self.title, what="The title", longest=200))
        written = "\n".join(self.introduction_lines)
        words = clean_label(
            written,
            what="The introduction",
            longest=limits.MAX_STATEMENT,
            lines=True,
            required=False,
        )
        if isinstance(self.introduction, str) or not words:
            put(self, "introduction", words)
        elif len(written) > limits.MAX_STATEMENT:
            raise ValidationError(f"The introduction has at most {limits.MAX_STATEMENT} characters, spaces included.")
        if len(self.questions) > limits.MAX_QUESTIONS_PER_VERSION:
            raise ValidationError(f"A survey has at most {limits.MAX_QUESTIONS_PER_VERSION} questions.")
        if len(self.rules) > limits.MAX_RULES_PER_VERSION:
            raise ValidationError(f"A survey has at most {limits.MAX_RULES_PER_VERSION} conditions.")
        put(self, "_by_id", {question.id: question for question in self.questions})
        self._refuse_repeats("questions share the id", [question.id for question in self.questions])
        self._refuse_loose_steps()
        self._refuse_repeats("conditions are set on the question", [rule.question_id for rule in self.rules])
        if sum(rule.when.size() for rule in self.rules) > limits.MAX_TOTAL_AST_NODES:
            raise LogicTooComplexError(f"A survey's conditions have at most {limits.MAX_TOTAL_AST_NODES} parts in all.")
        for question in self.questions:
            if len(references(question.label) + references(question.help_text)) > limits.MAX_PIPING_REFS_PER_QUESTION:
                raise LogicTooComplexError(
                    f"A question repeats at most {limits.MAX_PIPING_REFS_PER_QUESTION} earlier answers.",
                    details={"question": question.id},
                )

    @staticmethod
    def _refuse_repeats(problem: str, ids: list[str]) -> None:
        repeated = [name for name, count in Counter(ids).items() if count > 1]
        if repeated:
            raise ValidationError(f"Two {problem} {repeated[0]!r}.")

    @property
    def introduction_lines(self) -> list[str]:
        """The words of the introduction, without their formatting."""
        return [self.introduction] if isinstance(self.introduction, str) else self.introduction.lines

    def _refuse_loose_steps(self) -> None:
        if len(self.steps) > limits.MAX_STEPS_PER_VERSION:
            raise ValidationError(f"A survey has at most {limits.MAX_STEPS_PER_VERSION} steps.")
        starts = {step.first_question for step in self.steps}
        in_order = [question.id for question in self.questions if question.id in starts]
        if [step.first_question for step in self.steps] != in_order:
            raise ValidationError("Each step starts with a different question, in the order of the questions.")
        if self.steps and in_order[0] != self.questions[0].id:
            raise ValidationError("The first step starts with the first question.")

    @property
    def conditions(self) -> dict[str, Condition]:
        return {rule.question_id: rule.when for rule in self.rules}

    @property
    def telling_question(self) -> Question | None:
        """The first whose answer can show who gave it: a file, or something they write."""
        return next((q for q in self.questions if isinstance(q, (*FREE_TEXT, EvidenceReference))), None)

    @property
    def optional_formality(self) -> Question | None:
        """The first that may be skipped and has one possible answer, so that whoever answered said just that."""
        return next((q for q in self.questions if q.has_one_answer and not q.required), None)

    def question(self, question_id: str) -> Question | None:
        return self._by_id.get(question_id)
