"""Every staff write about surveys sent twice with one key: the retry says the same, and only an id is kept."""

from __future__ import annotations

import uuid

import pytest

from apps.surveys.models import SurveySubmission
from tests.people import send, signed_in
from tests.surveys.support import World, choice, rows, words
from tests.test_retried_writes import SURVEYS, Twice, retried_routes, stored

pytestmark = [pytest.mark.django_db, pytest.mark.security_authz]


def test_every_write_answers_a_retry_the_same_and_stores_only_an_id(world: World) -> None:
    world.people(1)
    twice = Twice(signed_in(world.coordinator))

    asked = {"name": "Mood", "question": choice("mood", "good", "bad")}
    item = f"survey-builder/question-bank/{twice('survey-builder/question-bank', asked)['id']}"
    twice(item, {"name": "How they feel"}, version=1, method="patch")
    twice(f"{item}/versions", {"question": choice("mood", "good", "fair", "bad")}, version=2)
    twice(f"{item}/archive", {"reason": "No longer asked"}, version=3)
    twice(f"{item}/restore", {}, version=4)

    definition = {"title": "Check-in", "questions": [choice("studying"), words("comment")]}
    made = twice("survey-builder/instruments", {"code": "CHECK", "definition": definition})
    template = f"survey-builder/instruments/{made['id']}"
    twice(f"{template}/draft", {"definition": definition}, version=1, method="put")
    published = twice(f"{template}/publish", {}, version=2)
    twice(f"{template}/draft", {"definition": definition}, version=3, method="put")
    twice(f"{template}/discard-draft", {}, version=4)
    first = published["versions"][0]["id"]
    twice(f"{template}/clone", {"code": "COPY", "version_id": first})

    terms = {
        "instrument_id": published["id"],
        "template_version": 1,
        "title": "Check-in",
        "mode": "identified",
        "closes_on": world.today.isoformat(),
    }
    campaign, dropped = (f"survey-campaigns/{twice('survey-campaigns', terms)['id']}" for _ in range(2))
    twice(campaign, {"title": "Yearly check-in"}, version=1, method="patch")
    opened = twice(f"{campaign}/open", {}, version=2)
    twice(f"{template}/versions/{first}/retire", {}, version=5)
    [mine] = signed_in(world.graduates[0][0]).get("/api/v1/portal/surveys").json()["items"]
    sent = send(
        signed_in(world.graduates[0][0]),
        f"/api/v1/portal/surveys/{mine['id']}/submit",
        {"answers": {"studying": "yes"}},
        version=mine["version"],
    )
    assert sent.status_code == 200, sent.content
    [submission] = rows(SurveySubmission)
    twice(f"survey-submissions/{submission.pk}/notes", {"body": "Well done"})
    twice(f"{campaign}/close", {}, version=opened["version"])

    bodies = stored()
    assert bodies
    assert all(set(body) == {"id"} for body in bodies), bodies

    key = uuid.uuid4().hex
    gone = [send(twice.client, f"/api/v1/{dropped}", version=1, key=key, method="delete").status_code for _ in range(2)]
    assert gone == [204, 204]
    assert twice.used | {"survey-campaign:DELETE"} == retried_routes(SURVEYS)
