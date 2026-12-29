"""The endpoints as a browser uses them."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from django.test import Client

from apps.exports.models import ExportFormat
from apps.exports.services.rendering import FORMATS
from apps.identity.domain.roles import Role
from apps.surveys.models import SurveySubmission
from tests.people import signed_in, staff
from tests.surveys.support import World, choice, options, rows, shown_when, words

pytestmark = pytest.mark.django_db
BUILDER = "/api/v1/survey-builder"
CAMPAIGNS = "/api/v1/survey-campaigns"
DEFINITION = {
    "title": "Yearly check-in",
    "questions": [choice("studying"), choice("course", "arts", "science"), words("comment")],
    "rules": [shown_when("course", "studying", "yes")],
}


def call(client: Client, method: str, path: str, body: Any = None, etag: str = "", status: int = 200) -> Any:
    headers = {"Idempotency-Key": uuid.uuid4().hex} | ({"If-Match": etag} if etag else {})
    response = client.generic(method, path, json.dumps(body or {}), content_type="application/json", headers=headers)
    assert response.status_code == status, response.content[:500]
    return response


def test_a_survey_from_first_draft_to_figures(world: World) -> None:
    world.people(2)
    office = signed_in(world.coordinator)
    made = call(office, "POST", f"{BUILDER}/instruments", {"code": "yearly", "definition": DEFINITION}, status=201)
    path = f"{BUILDER}/instruments/{made.json()['id']}"
    changed = {**DEFINITION, "introduction": "Two minutes"}
    saved = call(office, "PUT", f"{path}/draft", {"definition": changed}, made["ETag"])
    published = call(office, "POST", f"{path}/publish", {}, saved["ETag"])
    version = published.json()["versions"][0]
    assert (version["status"], version["template_version"]) == ("published", 1)
    shown = call(office, "GET", f"{path}/versions/{version['id']}").json()
    assert shown["definition"]["introduction"] == "Two minutes"
    assert shown["definition"]["steps"] == []

    terms = {
        "instrument_id": made.json()["id"],
        "template_version": 1,
        "title": "Check-in",
        "mode": "identified",
        "min_k_anonymity": 1,
        "closes_on": world.today.isoformat(),
    }
    campaign = call(office, "POST", CAMPAIGNS, terms, status=201)
    here = f"{CAMPAIGNS}/{campaign.json()['id']}"
    assert call(office, "GET", f"{here}/audience").json() == {"eligible_count": 2}
    opened = call(office, "POST", f"{here}/open", {}, campaign["ETag"])

    graduate = signed_in(world.graduates[0][0])
    [waiting] = graduate.get("/api/v1/portal/surveys").json()["items"]
    mine = f"/api/v1/portal/surveys/{waiting['id']}"
    survey = graduate.get(mine)
    assert survey.json()["takes_answers"] is True
    draft = call(graduate, "PUT", f"{mine}/draft", {"answers": {"studying": "yes"}}, survey["ETag"])
    assert draft.json()["answers"] == {"studying": "yes"}
    call(graduate, "PUT", f"{mine}/draft", {"answers": {}}, survey["ETag"], status=412)
    answers = {"studying": "yes", "course": "arts", "comment": "Going well"}
    call(graduate, "POST", f"{mine}/submit", {"answers": answers}, draft["ETag"])
    call(graduate, "PUT", f"{mine}/draft", {"answers": answers}, draft["ETag"], status=409)

    [listed] = office.get(f"{here}/submissions").json()["items"]
    detail = f"/api/v1/survey-submissions/{listed['id']}"
    assert office.get(detail).json()["answers"] == answers
    note = call(office, "POST", f"{detail}/notes", {"body": "Well done"}, status=201)
    assert [one["id"] for one in office.get(f"{detail}/notes").json()["items"]] == [note.json()["id"]]
    assert graduate.get(f"{detail}/notes").status_code == 403

    closed = call(office, "POST", f"{here}/close", {}, opened["ETag"]).json()
    assert (closed["status"], closed["submitted_count"]) == ("closed", "1")
    figures = office.get(f"{here}/results").json()
    assert figures["submitted_count"] == 1
    file = call(office, "POST", f"{here}/export")
    assert file["Content-Type"] == FORMATS[ExportFormat.CSV].mime
    assert "attachment" in file["Content-Disposition"]


def test_conditions_that_cannot_work_are_explained(world: World) -> None:
    office = signed_in(world.coordinator)
    loop = {
        "title": "Loop",
        "questions": [choice("one"), choice("two")],
        "rules": [shown_when("one", "two", "yes"), shown_when("two", "one", "yes")],
    }
    problems = call(office, "POST", f"{BUILDER}/validate", {"definition": loop}).json()["problems"]
    assert "cycle" in {problem["code"] for problem in problems}
    made = call(office, "POST", f"{BUILDER}/instruments", {"code": "loop", "definition": loop}, status=201)
    path = f"{BUILDER}/instruments/{made.json()['id']}/publish"
    refused = call(office, "POST", path, {}, made["ETag"], status=422).json()["error"]
    assert refused["code"] == "logic_invalid"
    assert refused["details"]["problems"]


def test_conditions_too_complex_to_check_are_refused(world: World) -> None:
    wide = [
        {
            "kind": "multi_select",
            "id": f"q{index}",
            "label": f"Question {index}",
            "options": options(*(f"o{number}" for number in range(50))),
        }
        for index in range(7)
    ]
    parts = [{"op": "contains_any", "question": f"q{index}", "values": ["o1"]} for index in range(7)]
    definition = {
        "title": "Wide",
        "questions": [*wide, choice("last")],
        "rules": [{"question_id": "last", "when": {"op": "all", "of": parts}}],
    }
    office = signed_in(world.coordinator)
    refused = call(office, "POST", f"{BUILDER}/validate", {"definition": definition}, status=422)
    assert refused.json()["error"]["code"] == "logic_too_complex"


@pytest.mark.parametrize(
    "change",
    [
        {"extra": True},
        {"questions": [{**choice("one"), "script": "x"}]},
        {"questions": [{**choice("one"), "kind": "code"}]},
        {"questions": [{**choice("one"), "label": "=1+1"}]},
        {"questions": [{**choice("one"), "label": "a\u202eb"}]},
        {"rules": [{"question_id": "one", "when": {"op": "eval", "question": "one", "value": "x"}}]},
    ],
)
def test_a_definition_holds_nothing_else(world: World, change: dict[str, Any]) -> None:
    office = signed_in(world.coordinator)
    body = {"definition": {**DEFINITION, **change}}
    assert call(office, "POST", f"{BUILDER}/validate", body, status=400).json()["error"]


def test_the_wrong_people_are_refused(world: World) -> None:
    campaign = world.opened()
    graduate, office = signed_in(world.graduates[0][0]), signed_in(staff(Role.RECORDS_STEWARD))
    for path in (f"{BUILDER}/instruments", f"{BUILDER}/question-bank", CAMPAIGNS, f"{CAMPAIGNS}/{campaign.pk}/results"):
        assert graduate.get(path).status_code == 403
    call(office, "POST", f"{BUILDER}/instruments", {"code": "no", "definition": DEFINITION}, status=403)
    assert office.get("/api/v1/portal/surveys").status_code == 403
    assert not rows(SurveySubmission)


def test_a_repeated_request_makes_one_survey(world: World) -> None:
    office, key = signed_in(world.coordinator), uuid.uuid4().hex
    body = {"code": "once", "definition": DEFINITION}
    first, second = (
        office.post(f"{BUILDER}/instruments", body, content_type="application/json", headers={"Idempotency-Key": key})
        for _ in range(2)
    )
    assert (first.status_code, second.status_code) == (201, 201)
    assert first.json()["id"] == second.json()["id"]
