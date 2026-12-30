"""The ten kinds of question, what each one accepts as an answer, and how that answer is kept.

An answer is plain JSON: a string, a list of strings, or an object. Numbers travel as text, so none ever passes
through a binary fraction. ``clean`` returns None for a question left unanswered.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from apps.platform.domain.days import day_text
from apps.platform.domain.errors import ValidationError
from apps.surveys.domain import limits
from apps.surveys.domain.text import clean_answer, clean_label

type Answer = str | list[str] | dict[str, str | bool]
type Answers = dict[str, Answer]

NOT_APPLICABLE = "na"
ACCEPTED, DECLINED = "accepted", "declined"
_QUESTION_ID = re.compile(r"[a-z][a-z0-9_]{0,31}")
_CHOICE_ID = re.compile(r"[a-z0-9][a-z0-9_]{0,31}")
_NUMBER = re.compile(r"-?[0-9]{1,12}(\.[0-9]{1,4})?")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_WRONG_SHAPE = "This answer is not in the form the question asks for."


def _put(target: object, **values: object) -> None:
    for name, value in values.items():
        object.__setattr__(target, name, value)


def parse_number(text: str) -> Decimal | None:
    return Decimal(text) if _NUMBER.fullmatch(text) else None


def parse_day(text: str) -> date | None:
    if not _DAY.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def statement_digest(statement: str) -> str:
    return hashlib.sha256(statement.encode("utf-8")).hexdigest()


def _text(raw: object) -> str:
    if not isinstance(raw, str):
        raise ValidationError(_WRONG_SHAPE)
    return raw.strip()


def _distinct(raw: object) -> list[str]:
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ValidationError(_WRONG_SHAPE)
    if len(set(raw)) != len(raw):
        raise ValidationError("Each choice can be made once.")
    return raw


@dataclass(frozen=True, slots=True, kw_only=True)
class QuestionChoice:
    """An option, or a row or column of a grid."""

    id: str
    label: str

    def __post_init__(self) -> None:
        if not _CHOICE_ID.fullmatch(self.id):
            raise ValidationError("A choice id has lower-case letters, digits and underscores, 32 at most.")
        _put(self, label=clean_label(self.label, what="A choice's text", longest=limits.MAX_OPTION_LABEL))


def _check_choices(choices: Sequence[QuestionChoice], what: str, fewest: int, most: int) -> None:
    if not fewest <= len(choices) <= most:
        raise ValidationError(f"A question of this kind has {fewest} to {most} {what}.")
    if len({choice.id for choice in choices}) != len(choices):
        raise ValidationError(f"Two {what} of one question share an id.")
    if len({choice.label for choice in choices}) != len(choices):
        raise ValidationError(f"Two {what} of one question have the same text.")


@dataclass(frozen=True, slots=True, kw_only=True)
class _Question:
    id: str
    label: str
    help_text: str = ""
    required: bool = True
    # Whether an answer may ever count towards a decision about someone's eligibility. Off unless an author says so.
    eligibility_safe: bool = False
    # The version of the question bank's item this was copied from.
    bank_version_id: str = ""

    @property
    def has_one_answer(self) -> bool:
        """Whether everybody who answers can only say the same."""
        return False

    def _tidy(self) -> None:
        if not _QUESTION_ID.fullmatch(self.id):
            raise ValidationError(
                "A question id starts with a lower-case letter and has letters, digits and underscores, 32 at most."
            )
        _put(
            self,
            label=clean_label(self.label, what="The question", longest=limits.MAX_LABEL),
            help_text=clean_label(
                self.help_text, what="The help text", longest=limits.MAX_LABEL, lines=True, required=False
            ),
        )
        if self.bank_version_id:
            try:
                _put(self, bank_version_id=str(uuid.UUID(self.bank_version_id)))
            except ValueError:
                raise ValidationError("bank_version_id must be the id of a question bank version.") from None


@dataclass(frozen=True, slots=True, kw_only=True)
class SingleSelect(_Question):
    kind: Literal["single_select"] = "single_select"
    options: tuple[QuestionChoice, ...]

    def __post_init__(self) -> None:
        self._tidy()
        _check_choices(self.options, "options", limits.MIN_OPTIONS, limits.MAX_OPTIONS)

    def clean(self, raw: object, today: date) -> Answer | None:
        chosen = _text(raw)
        if chosen and chosen not in {option.id for option in self.options}:
            raise ValidationError("Choose one of the options.")
        return chosen or None


@dataclass(frozen=True, slots=True, kw_only=True)
class MultiSelect(_Question):
    kind: Literal["multi_select"] = "multi_select"
    options: tuple[QuestionChoice, ...]
    min_selected: int = 1
    # None: as many as there are.
    max_selected: int | None = None
    # Options that can only be chosen alone, such as "None of these".
    exclusive: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        self._tidy()
        _check_choices(self.options, "options", limits.MIN_OPTIONS, limits.MAX_OPTIONS)
        ids = {option.id for option in self.options}
        if len(set(self.exclusive)) != len(self.exclusive) or not set(self.exclusive) <= ids:
            raise ValidationError("An exclusive option must be one of the question's options, named once.")
        together = len(ids) - len(self.exclusive)
        if not 1 <= self.min_selected <= self.most <= max(together, 1):
            raise ValidationError("The fewest and most choices must fit the options that can be chosen together.")

    @property
    def has_one_answer(self) -> bool:
        return not self.exclusive and self.min_selected == len(self.options)

    @property
    def most(self) -> int:
        return len(self.options) - len(self.exclusive) if self.max_selected is None else self.max_selected

    def clean(self, raw: object, today: date) -> Answer | None:
        chosen = set(_distinct(raw))
        if not chosen:
            return None
        if chosen - {option.id for option in self.options}:
            raise ValidationError("Choose from the options.")
        if chosen & set(self.exclusive):
            if len(chosen) > 1:
                raise ValidationError("One of these options can only be chosen on its own.")
        elif not self.min_selected <= len(chosen) <= self.most:
            raise ValidationError(f"Choose from {self.min_selected} to {self.most} options.")
        return [option.id for option in self.options if option.id in chosen]


@dataclass(frozen=True, slots=True, kw_only=True)
class LikertScale(_Question):
    kind: Literal["likert_scale"] = "likert_scale"
    min_value: int = 1
    max_value: int = 5
    min_label: str = ""
    max_label: str = ""
    allow_na: bool = False

    def __post_init__(self) -> None:
        self._tidy()
        if self.min_value not in (0, 1) or not 3 <= self.max_value <= 10:
            raise ValidationError("A scale starts at 0 or 1 and ends between 3 and 10.")
        for name in ("min_label", "max_label"):
            text = clean_label(
                getattr(self, name), what="A scale's label", longest=limits.MAX_OPTION_LABEL, required=False
            )
            _put(self, **{name: text})

    @property
    def points(self) -> list[str]:
        numbers = [str(point) for point in range(self.min_value, self.max_value + 1)]
        return [*numbers, NOT_APPLICABLE] if self.allow_na else numbers

    def clean(self, raw: object, today: date) -> Answer | None:
        chosen = _text(raw)
        if chosen and chosen not in self.points:
            raise ValidationError(f"Choose a number from {self.min_value} to {self.max_value}.")
        return chosen or None


@dataclass(frozen=True, slots=True, kw_only=True)
class Numeric(_Question):
    kind: Literal["numeric"] = "numeric"
    min_value: str
    max_value: str
    # Digits after the decimal point.
    scale: int = 0
    unit: str = ""

    def __post_init__(self) -> None:
        self._tidy()
        if not 0 <= self.scale <= limits.MAX_SCALE:
            raise ValidationError(f"A number has 0 to {limits.MAX_SCALE} digits after the point.")
        least, most = self.parse(self.min_value), self.parse(self.max_value)
        if least is None or most is None or least > most:
            raise ValidationError("Give the smallest and largest number, with no more digits than the question takes.")
        _put(
            self,
            min_value=self.written(least),
            max_value=self.written(most),
            unit=clean_label(self.unit, what="The unit", longest=20, required=False),
        )

    @property
    def has_one_answer(self) -> bool:
        return self.min_value == self.max_value

    @property
    def step(self) -> Decimal:
        return Decimal(1).scaleb(-self.scale)

    def written(self, number: Decimal) -> str:
        return f"{abs(number) if number == 0 else number:.{self.scale}f}"

    def parse(self, text: str) -> Decimal | None:
        """The number, unless it is written with more digits than the question takes."""
        number = parse_number(text)
        return number if number is not None and len(text.partition(".")[2]) <= self.scale else None

    def clean(self, raw: object, today: date) -> Answer | None:
        text = _text(raw)
        if not text:
            return None
        number = self.parse(text)
        if number is None:
            raise ValidationError(
                f"Enter a number with up to {self.scale} digits after the point."
                if self.scale
                else "Enter a whole number."
            )
        if not Decimal(self.min_value) <= number <= Decimal(self.max_value):
            raise ValidationError(f"Enter a number from {self.min_value} to {self.max_value}.")
        return self.written(number)


@dataclass(frozen=True, slots=True, kw_only=True)
class DateBound:
    """A fixed day, or one counted from the day the question is answered."""

    on: str = ""
    days_from_today: int | None = None

    def __post_init__(self) -> None:
        if bool(self.on) == (self.days_from_today is not None):
            raise ValidationError("Give a date limit as a day or as days from today, not both.")
        if self.on and parse_day(self.on) is None:
            raise ValidationError("Write a date limit as YYYY-MM-DD.")
        if self.days_from_today is not None and abs(self.days_from_today) > limits.MAX_RELATIVE_DAYS:
            raise ValidationError("A date limit is at most a hundred years away.")

    def day(self, today: date) -> date:
        if self.days_from_today is None:
            return date.fromisoformat(self.on)
        return today + timedelta(days=self.days_from_today)


@dataclass(frozen=True, slots=True, kw_only=True)
class DateQuestion(_Question):
    kind: Literal["date"] = "date"
    earliest: DateBound | None = None
    latest: DateBound | None = None

    def __post_init__(self) -> None:
        self._tidy()
        first, last = self.earliest, self.latest
        if first is None or last is None or bool(first.on) != bool(last.on):
            return
        # Any day will do here: both limits are fixed, or both move with it.
        if first.day(date(2000, 1, 1)) > last.day(date(2000, 1, 1)):
            raise ValidationError("The earliest day must not come after the latest.")

    @property
    def has_one_answer(self) -> bool:
        return self.earliest is not None and self.earliest == self.latest

    def clean(self, raw: object, today: date) -> Answer | None:
        text = _text(raw)
        if not text:
            return None
        day = parse_day(text)
        if day is None:
            raise ValidationError("Enter a date as YYYY-MM-DD.")
        if self.earliest is not None and day < self.earliest.day(today):
            raise ValidationError(f"Enter a date from {day_text(self.earliest.day(today))}.")
        if self.latest is not None and day > self.latest.day(today):
            raise ValidationError(f"Enter a date up to {day_text(self.latest.day(today))}.")
        return text


@dataclass(frozen=True, slots=True, kw_only=True)
class ShortText(_Question):
    kind: Literal["short_text"] = "short_text"
    max_length: int = limits.MAX_SHORT_TEXT

    def __post_init__(self) -> None:
        self._tidy()
        if not 1 <= self.max_length <= limits.MAX_SHORT_TEXT:
            raise ValidationError(f"A short answer has at most {limits.MAX_SHORT_TEXT} characters.")

    def clean(self, raw: object, today: date) -> Answer | None:
        return clean_answer(_text(raw), longest=self.max_length, lines=False) or None


@dataclass(frozen=True, slots=True, kw_only=True)
class LongText(_Question):
    kind: Literal["long_text"] = "long_text"
    max_length: int = limits.MAX_LONG_TEXT

    def __post_init__(self) -> None:
        self._tidy()
        if not 1 <= self.max_length <= limits.MAX_LONG_TEXT:
            raise ValidationError(f"A long answer has at most {limits.MAX_LONG_TEXT} characters.")

    def clean(self, raw: object, today: date) -> Answer | None:
        return clean_answer(_text(raw), longest=self.max_length, lines=True) or None


@dataclass(frozen=True, slots=True, kw_only=True)
class MatrixGrid(_Question):
    kind: Literal["matrix_grid"] = "matrix_grid"
    rows: tuple[QuestionChoice, ...]
    columns: tuple[QuestionChoice, ...]
    require_all_rows: bool = False

    def __post_init__(self) -> None:
        self._tidy()
        _check_choices(self.rows, "rows", 1, limits.MAX_ROWS)
        _check_choices(self.columns, "columns", limits.MIN_COLUMNS, limits.MAX_COLUMNS)

    def clean(self, raw: object, today: date) -> Answer | None:
        if not isinstance(raw, dict):
            raise ValidationError(_WRONG_SHAPE)
        columns = {column.id for column in self.columns}
        chosen = {row: column for row, column in raw.items() if column != ""}
        if set(chosen) - {row.id for row in self.rows} or not all(
            isinstance(column, str) and column in columns for column in chosen.values()
        ):
            raise ValidationError("Choose one of the columns in each row.")
        if not chosen:
            return None
        if self.require_all_rows and len(chosen) != len(self.rows):
            raise ValidationError("Answer every row.")
        return {row.id: chosen[row.id] for row in self.rows if row.id in chosen}


@dataclass(frozen=True, slots=True, kw_only=True)
class EvidenceReference(_Question):
    """Files, by the ids of documents the person added. Whose they are is checked where documents are kept."""

    kind: Literal["evidence_reference"] = "evidence_reference"
    max_files: int = 1

    def __post_init__(self) -> None:
        self._tidy()
        if not 1 <= self.max_files <= limits.MAX_EVIDENCE_FILES:
            raise ValidationError(f"A question takes 1 to {limits.MAX_EVIDENCE_FILES} files.")

    def clean(self, raw: object, today: date) -> Answer | None:
        given = _distinct(raw)
        try:
            files = [str(uuid.UUID(item)) for item in given]
        except ValueError:
            raise ValidationError(_WRONG_SHAPE) from None
        if len(set(files)) != len(files) or len(files) > self.max_files:
            raise ValidationError(f"Attach up to {self.max_files} different files.")
        return files or None


@dataclass(frozen=True, slots=True, kw_only=True)
class ConsentAcknowledgment(_Question):
    kind: Literal["consent_acknowledgment"] = "consent_acknowledgment"
    statement_text: str
    policy_version: str
    must_accept: bool = True
    # Worked out here. One that is sent must match, so nobody can publish a statement under another's digest.
    statement_sha256: str = ""

    def __post_init__(self) -> None:
        self._tidy()
        statement = clean_label(self.statement_text, what="The statement", longest=limits.MAX_STATEMENT, lines=True)
        digest = statement_digest(statement)
        if self.statement_sha256 not in ("", digest):
            raise ValidationError("statement_sha256 is not the digest of this statement.")
        _put(
            self,
            statement_text=statement,
            statement_sha256=digest,
            policy_version=clean_label(self.policy_version, what="The policy version", longest=64),
        )

    @property
    def has_one_answer(self) -> bool:
        return self.must_accept

    def clean(self, raw: object, today: date) -> Answer | None:
        if raw in ("", {}):
            return None
        if not isinstance(raw, dict) or set(raw) != {"accepted", "statement_sha256"}:
            raise ValidationError(_WRONG_SHAPE)
        accepted, digest = raw["accepted"], raw["statement_sha256"]
        if not isinstance(accepted, bool) or not isinstance(digest, str) or not _DIGEST.fullmatch(digest):
            raise ValidationError(_WRONG_SHAPE)
        if digest != self.statement_sha256:
            raise ValidationError("The statement you were shown is not the current one. Reload the survey.")
        if self.must_accept and not accepted:
            raise ValidationError("You need to accept this statement to send the survey.")
        return {"accepted": accepted, "statement_sha256": digest}


type Question = (
    SingleSelect
    | MultiSelect
    | LikertScale
    | Numeric
    | DateQuestion
    | ShortText
    | LongText
    | MatrixGrid
    | EvidenceReference
    | ConsentAcknowledgment
)
QUESTION_KINDS = (
    SingleSelect,
    MultiSelect,
    LikertScale,
    Numeric,
    DateQuestion,
    ShortText,
    LongText,
    MatrixGrid,
    EvidenceReference,
    ConsentAcknowledgment,
)
FREE_TEXT = (ShortText, LongText)


def choice_labels(choices: Collection[QuestionChoice]) -> dict[str, str]:
    return {choice.id: choice.label for choice in choices}
