"""What anyone can learn about who gave an anonymous answer: from the tables, the counts and the figures."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping, Sequence
from datetime import timedelta

import pytest

from apps.beneficiaries.models import Beneficiary
from apps.exports.models import ExportFormat
from apps.exports.services.rendering import FORMATS, Sheet
from apps.identity.models import AppUser
from apps.platform.models import AuditEvent, IdempotencyRecord, OutboxMessage
from apps.surveys.domain.enums import SurveyAssignmentStatus
from apps.surveys.domain.errors import ResultsWithheldError
from apps.surveys.domain.questions import Answer
from apps.surveys.domain.results import summarize
from apps.surveys.models import (
    SurveyAnonymousResponse,
    SurveyAssignment,
    SurveyCampaign,
    SurveySubmission,
)
from apps.surveys.services import campaigns, results
from tests.people import signed_in
from tests.surveys.support import World, choice, definition, fresh, rows
from tests.surveys.test_questions_and_logic import question

pytestmark = pytest.mark.django_db
MOOD = definition(choice("mood", "good", "fair", "bad"))


def test_an_anonymous_answer_keeps_no_trace_of_who_or_when(world: World) -> None:
    campaign = world.anonymous(MOOD)
    before = world.assignment(campaign)
    later = world.now + timedelta(days=3)
    world.save(campaign, {"mood": "bad"}, now=world.now + timedelta(days=2))
    already = {event.pk for event in rows(AuditEvent)}
    queued = len(rows(OutboxMessage))
    world.send(campaign, {"mood": "bad"}, now=later)

    mine = world.assignment(campaign)
    assert mine.status == SurveyAssignmentStatus.COMPLETED.value
    assert (mine.completed_on, mine.updated_at) == (None, campaign.opens_at)
    assert mine.updated_at == before.updated_at

    [stored] = rows(SurveyAnonymousResponse, campaign=campaign)
    assert stored.bucket_date == campaign.closes_on
    assert stored.structured_answers_json == {"mood": "bad"}
    assert not rows(SurveySubmission)
    assert len(rows(OutboxMessage)) == queued

    [event] = [event for event in rows(AuditEvent) if event.pk not in already]
    assert event.action == "survey.anonymous_response.recorded"
    assert (event.actor_id, event.actor_role, event.ip_hash) == (None, "", "")
    assert event.resource_id == str(campaign.pk)
    assert event.request_id == "withheld"
    assert str(stored.pk) not in str(event.metadata)


def test_an_anonymous_answer_points_at_nobody() -> None:
    related = {field.related_model for field in SurveyAnonymousResponse._meta.get_fields() if field.is_relation}
    assert related == {SurveyCampaign}
    assert not related & {AppUser, Beneficiary, SurveyAssignment}
    names = {field.name for field in SurveyAnonymousResponse._meta.get_fields()}
    assert not {name for name in names if name.endswith("_at")}


def test_sending_over_http_leaves_no_stored_request(world: World) -> None:
    """A stored request holds its sender and a digest of its body, which would find the answers again."""
    campaign = world.anonymous(MOOD)
    mine = world.assignment(campaign)
    client = signed_in(world.graduates[0][0])
    path = f"/api/v1/portal/surveys/{mine.pk}"
    etag = client.get(path)["ETag"]
    body = {"answers": {"mood": "good"}}

    def headers(tag: str) -> dict[str, str]:
        return {"If-Match": tag, "Idempotency-Key": "a-key"}

    saved = client.put(f"{path}/draft", body, content_type="application/json", headers=headers(etag))
    assert saved.status_code == 200, saved.content
    sent = client.post(f"{path}/submit", body, content_type="application/json", headers=headers(saved["ETag"]))
    assert sent.status_code == 200, sent.content
    assert (sent.json()["status"], sent.json()["completed_on"], sent.json()["answers"]) == ("completed", None, {})
    [stored] = rows(SurveyAnonymousResponse, campaign=campaign)
    assert str(stored.pk) not in sent.content.decode()
    assert not rows(IdempotencyRecord)


def test_the_count_moves_in_steps_until_the_campaign_closes(world: World) -> None:
    campaign = world.anonymous(MOOD)

    def shown() -> str:
        return campaigns.get_campaign(world.coordinator, campaign.pk, now=world.now).submitted

    seen = [shown()]
    for index in range(6):
        world.send(campaign, {"mood": "good"}, index)
        seen.append(shown())
    assert seen == ["<5"] * 5 + ["5-9"] * 2
    world.closed(campaign)
    assert shown() == "6"


def test_figures_wait_for_the_close_and_for_enough_people(world: World) -> None:
    small = world.anonymous(MOOD)
    for index in range(4):
        world.send(small, {"mood": "good"}, index)
    with pytest.raises(ResultsWithheldError, match="closed"):
        results.campaign_results(world.coordinator, small.pk, now=world.now)
    world.closed(small)
    with pytest.raises(ResultsWithheldError, match="5 people"):
        results.campaign_results(world.coordinator, small.pk, now=world.now)


def _counts(responses: Sequence[Mapping[str, Answer]], limit: int = 5) -> dict[str, int | None]:
    [figures] = summarize(MOOD, responses, limit, anonymous=True)
    return {"answered": figures.answered, **{cell.option_id: cell.count for cell in figures.cells}}


def test_a_small_count_cannot_be_found_by_subtraction() -> None:
    """Eight good and two bad: with the total and either count, the other follows."""
    found = _counts([{"mood": "good"}] * 8 + [{"mood": "bad"}] * 2)
    known = [value for name, value in found.items() if name != "answered" and value is not None]
    assert found["bad"] is None
    assert 10 - sum(known) >= 5 or len(known) < 2
    assert found["good"] is None


def test_counts_that_tell_about_nobody_are_given(world: World) -> None:
    found = _counts([{"mood": "good"}] * 8 + [{"mood": "bad"}] * 7)
    assert (found["answered"], found["good"], found["bad"]) == (15, 8, 7)


def test_every_cell_of_the_file_is_safe_to_open(world: World) -> None:
    """The titles are refused at the door, so the hostile text is put behind the checks here."""
    campaign = world.anonymous(MOOD, people=6)
    for index in range(6):
        world.send(campaign, {"mood": "good"}, index)
    closed = world.closed(campaign)
    found = results.campaign_results(world.coordinator, closed.pk, now=world.now)
    hostile = ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1+1", "\u202e=1+1"]
    for text in hostile:
        found.campaign.title = text
        object.__setattr__(found.questions[0].question, "label", text)
        object.__setattr__(found.questions[0].cells[0], "label", text)
        object.__setattr__(found.questions[0].cells[0], "row_label", text)
        sheet = results.sheet_of(found)
        object.__setattr__(sheet, "header", (text, *sheet.header[1:]))
        for cell in _written(sheet):
            assert not cell.lstrip("\t\r\n \u202e").startswith(("=", "+", "-", "@")), repr(cell)


def _written(sheet: Sheet) -> list[str]:
    content = FORMATS[ExportFormat.CSV].write(sheet).decode("utf-8-sig")
    return [cell for row in csv.reader(io.StringIO(content, newline="")) for cell in row]


def test_the_file_names_the_kinds_of_questions_as_people_know_them(world: World) -> None:
    asked = definition(question("numeric", id="age", min_value="0", max_value="99"), choice("mood", "good", "bad"))
    campaign = world.opened(asked)
    sheet = results.sheet_of(
        results.Results(campaign, 1, summarize(asked, [{"age": "21", "mood": "good"}], 1, anonymous=False))
    )
    kinds = {row[0]: row[1] for row in sheet.rows if row[1]}
    assert list(kinds.values()) == ["Number", "One choice"]


def test_an_exported_file_is_recorded(world: World) -> None:
    campaign = world.anonymous(MOOD)
    for index in range(6):
        world.send(campaign, {"mood": "good"}, index)
    world.closed(campaign)
    content = results.export_results(world.coordinator, campaign.pk, now=world.now).decode("utf-8-sig")
    figures = {row[3]: row[4] for row in csv.reader(io.StringIO(content, newline="")) if row[0] == "Which mood?"}
    assert figures == {"Answered": "6", "Good": "Hidden", "Fair": "Hidden", "Bad": "Hidden"}
    assert rows(AuditEvent, action="survey.results.export", resource_id=str(campaign.pk))
    assert fresh(campaign).submitted_count == 6
