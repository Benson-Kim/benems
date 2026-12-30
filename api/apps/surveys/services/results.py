"""Figures for a whole campaign. They are the only way anyone sees anonymous answers."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime

from apps.exports.models import ExportFormat
from apps.exports.services.rendering import FORMATS, Sheet
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.surveys.domain.enums import CampaignStatus
from apps.surveys.domain.errors import ResultsWithheldError
from apps.surveys.domain.questions import ACCEPTED, Answer
from apps.surveys.domain.results import QuestionResult, summarize
from apps.surveys.models import SurveyAnonymousResponse, SurveyCampaign, SurveyDocumentLink, SurveySubmission
from apps.surveys.services.campaigns import CAMPAIGN, definition_of
from apps.surveys.services.context import Caller, Scope, find, reading, writing

HEADER = ("Question", "Kind", "Row", "Answer", "People")
WITHHELD = "Hidden"
KIND_WORDS: Mapping[str, str] = {
    "numeric": "Number",
    "single_select": "One choice",
    "multi_select": "Several choices",
    "likert_scale": "Scale",
    "matrix_grid": "Grid",
    "evidence_reference": "Files",
    "consent_acknowledgment": "Statement to accept",
}


@dataclass(frozen=True, slots=True)
class Results:
    campaign: SurveyCampaign
    submitted: int
    questions: list[QuestionResult]


def _responses(campaign: SurveyCampaign) -> list[dict[str, Answer]]:
    """Each person's answers. What they wrote or attached counts as answered, and no more than that is read."""
    if campaign.is_anonymous:
        anonymous = SurveyAnonymousResponse.objects.filter(campaign=campaign).order_by("pk")
        return list(anonymous.values_list("structured_answers_json", flat=True))
    attached: defaultdict[uuid.UUID, set[str]] = defaultdict(set)
    links = SurveyDocumentLink.objects.filter(submission__campaign=campaign)
    for submission_id, question_id in links.values_list("submission_id", "question_id"):
        attached[submission_id].add(question_id)
    named = SurveySubmission.objects.filter(campaign=campaign).order_by("pk")
    return [
        {**structured, **dict.fromkeys([*text, *attached[pk]], ACCEPTED)}
        for pk, structured, text in named.values_list("pk", "structured_answers_json", "sealed_text_answers_json")
    ]


def _load(caller: Caller, campaign_id: uuid.UUID) -> Results:
    shown = caller.within_reach(Action.SURVEY_VIEW, shared=True)
    campaign = find(SurveyCampaign.objects.filter(shown), campaign_id, "Campaign")
    caller.authorize(Action.SURVEY_VIEW, Scope.of(campaign))
    if campaign.status == CampaignStatus.DRAFT.value:
        raise ResultsWithheldError("This campaign has not opened yet.")
    if campaign.is_anonymous and campaign.status != CampaignStatus.CLOSED.value:
        # Two looks at open results differ by whoever answered in between.
        raise ResultsWithheldError("Anonymous results are given out once the campaign has closed.")
    with caller.elevated():
        responses = _responses(campaign)
        definition = definition_of(campaign)
    if campaign.is_anonymous and len(responses) != campaign.submitted_count:
        raise ResultsWithheldError("These answers have reached the end of the time they are kept.")
    figures = summarize(definition, responses, campaign.min_k_anonymity, anonymous=campaign.is_anonymous)
    return Results(campaign, len(responses), figures)


def campaign_results(user: AppUser, campaign_id: uuid.UUID, *, now: datetime) -> Results:
    with reading(user, now) as caller:
        return _load(caller, campaign_id)


def _figure(figure: int | str | None) -> int | str:
    return WITHHELD if figure is None else figure


def _rows(result: QuestionResult) -> list[tuple[str, str, str, str, int | str]]:
    question = result.question
    start = (question.label, KIND_WORDS.get(question.kind, question.kind.replace("_", " ").capitalize()))
    rows: list[tuple[str, str, str, str, int | str]] = [(*start, "", "Answered", _figure(result.answered))]
    rows += [(*start, cell.row_label, cell.label, _figure(cell.count)) for cell in result.cells]
    if result.has_mean:
        rows.append((*start, "", "Mean", _figure(result.mean)))
    return rows


def sheet_of(results: Results) -> Sheet:
    about: Mapping[str, str | int] = {
        "Campaign": results.campaign.title,
        "People who answered": results.submitted,
        "Smallest group shown": results.campaign.min_k_anonymity,
    }
    rows: list[tuple[str, str, str, str, int | str]] = [(name, "", "", "", value) for name, value in about.items()]
    for question in results.questions:
        rows += _rows(question)
    return Sheet(title=results.campaign.title, subtitle="", header=HEADER, rows=rows)


def export_results(user: AppUser, campaign_id: uuid.UUID, *, now: datetime) -> bytes:
    """The figures as a spreadsheet file. Every cell and heading goes through the exports' own cell rules."""
    with writing(user, now) as caller:
        results = _load(caller, campaign_id)
        decision = caller.authorize(Action.EXPORT_REQUEST, Scope.of(results.campaign))
        content = FORMATS[ExportFormat.CSV].write(sheet_of(results))
        caller.finish(decision, "survey.results.export", CAMPAIGN, results.campaign.pk)
        return content
