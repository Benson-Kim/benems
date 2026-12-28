"""A survey's definition as JSON, the form it is stored, sent and tested in."""

from __future__ import annotations

from typing import Annotated

from pydantic import ConfigDict, Field, TypeAdapter, with_config

from apps.surveys.domain.definition import Definition, Step
from apps.surveys.domain.logic import Condition, Rule
from apps.surveys.domain.questions import QUESTION_KINDS, DateBound, Question, QuestionChoice
from apps.surveys.domain.rich_text import RichText, TextHeading, TextList, TextListItem, TextParagraph, TextRun

_TEXT_PARTS = (TextRun, TextParagraph, TextHeading, TextListItem, TextList, RichText)

for part in (QuestionChoice, DateBound, *QUESTION_KINDS, Condition, Rule, Step, *_TEXT_PARTS, Definition):
    with_config(ConfigDict(extra="forbid"))(part)

type AnyQuestion = Annotated[Question, Field(discriminator="kind")]

DEFINITION: TypeAdapter[Definition] = TypeAdapter(Definition)
QUESTION: TypeAdapter[Question] = TypeAdapter(AnyQuestion)
