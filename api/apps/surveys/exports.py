"""Answers sent under a name, as an export. A second person approves each one, since answers are sensitive.

Anonymous answers have no dataset: their figures are the only thing given out."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from itertools import batched

from django.db.models import Q
from django.utils import timezone

from apps.exports.domain.datasets import Column, Reach, Row, RowScope, Sensitivity
from apps.identity.domain.policy import Action
from apps.identity.domain.roles import ScopeType
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.questions import (
    Answer,
    ConsentAcknowledgment,
    LikertScale,
    MatrixGrid,
    MultiSelect,
    Question,
    SingleSelect,
    choice_labels,
)
from apps.surveys.models import SurveyCampaign, SurveySubmission
from apps.surveys.services.campaigns import definition_of
from apps.surveys.services.submissions import unsealed

BATCH = 200


def said(question: Question, answer: Answer) -> str:
    """An answer in the words the person chose from."""
    match question:
        case SingleSelect() | MultiSelect():
            labels = choice_labels(question.options)
            chosen = answer if isinstance(answer, list) else [str(answer)]
            return ", ".join(labels.get(option, option) for option in chosen)
        case MatrixGrid() if isinstance(answer, dict):
            rows, columns = choice_labels(question.rows), choice_labels(question.columns)
            return "; ".join(f"{rows.get(row, row)}: {columns.get(str(column), '')}" for row, column in answer.items())
        case ConsentAcknowledgment() if isinstance(answer, dict):
            return "Accepted" if answer.get("accepted") is True else "Declined"
        case LikertScale() if answer == "na":
            return "Not applicable"
        case _:
            return str(answer)


def _within(reach: Reach) -> Q:
    if reach.everything:
        return Q()
    schools = [scope.scope_id for scope in reach.scopes if scope.scope_type == ScopeType.SCHOOL]
    return Q(beneficiary__school_id__in=schools)


class _Campaigns:
    """The title and questions of each campaign, read once, and as the system: a school's staff export their
    graduates' answers to campaigns run elsewhere too."""

    def __init__(self) -> None:
        self._known: dict[uuid.UUID, tuple[str, Definition]] = {}

    def of(self, row: SurveySubmission) -> tuple[str, Definition]:
        if row.campaign_id not in self._known:
            with rls_transaction(SYSTEM_CONTEXT):
                campaign = SurveyCampaign.objects.get(pk=row.campaign_id)
                self._known[campaign.pk] = (campaign.title, definition_of(campaign))
        return self._known[row.campaign_id]


class SurveyAnswers:
    key = "survey_answers"
    label = "Survey answers"
    row_scope = "One row for each answered question, from graduates of the schools you can see"
    columns = (
        Column("campaign", "Campaign", Sensitivity.NONE),
        Column("graduate_code", "Graduate code", Sensitivity.PERSONAL),
        Column("graduate", "Graduate", Sensitivity.PERSONAL),
        Column("sent_on", "Sent", Sensitivity.PERSONAL),
        Column("question", "Question", Sensitivity.NONE),
        Column("answer", "Answer", Sensitivity.SENSITIVE),
    )
    withheld = ("Anonymous answers", "Files sent with a survey", "Staff remarks")
    read_action = Action.SURVEY_VIEW
    row_sensitivity = Sensitivity.PERSONAL

    def rows(self, reach: Reach) -> Iterator[Row]:
        campaigns = _Campaigns()
        found = (
            SurveySubmission.objects.filter(_within(reach))
            .select_related("beneficiary")
            .order_by("campaign_id", "submitted_at", "id")
        )
        for batch in batched(found.iterator(chunk_size=BATCH), BATCH, strict=False):
            for row, text in zip(batch, unsealed(list(batch)), strict=True):
                answers: dict[str, Answer] = {**row.structured_answers_json, **text}
                title, definition = campaigns.of(row)
                for question in definition.questions:
                    if question.id not in answers:
                        continue
                    yield Row(
                        RowScope(ScopeType.SCHOOL, row.beneficiary.school_id),
                        (
                            title,
                            row.beneficiary.kh_code,
                            row.beneficiary.full_name,
                            timezone.localdate(row.submitted_at),
                            question.label,
                            said(question, answers[question.id]),
                        ),
                        frozenset({f"beneficiary:{row.beneficiary_id}"}),
                    )


DATASETS = (SurveyAnswers(),)
