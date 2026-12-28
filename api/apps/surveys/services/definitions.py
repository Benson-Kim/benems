"""A survey's definition as JSON, the form it is stored, sent and tested in."""

from __future__ import annotations

from typing import Annotated

from pydantic import ConfigDict, Field, TypeAdapter, with_config

from apps.surveys.domain.definition import Definition
from apps.surveys.domain.logic import Condition, Rule
from apps.surveys.domain.questions import QUESTION_KINDS, DateBound, Question, QuestionChoice

for part in (QuestionChoice, DateBound, *QUESTION_KINDS, Condition, Rule, Definition):
    with_config(ConfigDict(extra="forbid"))(part)

type AnyQuestion = Annotated[Question, Field(discriminator="kind")]

DEFINITION: TypeAdapter[Definition] = TypeAdapter(Definition)
QUESTION: TypeAdapter[Question] = TypeAdapter(AnyQuestion)
