"""Requests that arrive together, each on its own connection."""

from __future__ import annotations

import pytest

from apps.platform.domain.errors import ConflictError, PreconditionFailedError
from apps.surveys.models import SurveyAnonymousResponse, SurveyDraft, SurveySubmission
from tests.concurrency import together
from tests.surveys.support import World, fresh, new_world, rows

pytestmark = [pytest.mark.production_database, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def world(transactional_db: None) -> World:
    return new_world()


def test_a_late_draft_never_survives_the_survey_being_sent(world: World) -> None:
    campaign = world.opened()
    version = world.assignment(campaign).version
    saves = [lambda: world.save(campaign, {"studying": "yes"}, version=version) for _ in range(3)]
    sends = [lambda: world.send(campaign, {"studying": "no"}, version=version) for _ in range(3)]
    results = together(*saves, *sends)
    refused = [one for one in results if isinstance(one, Exception)]
    assert len(refused) == 5
    assert all(isinstance(one, ConflictError | PreconditionFailedError) for one in refused), refused
    assert len(rows(SurveySubmission)) + len(rows(SurveyDraft)) == 1


def test_closing_counts_every_answer_that_was_taken(world: World) -> None:
    campaign = world.anonymous(people=6)
    results = together(
        *(lambda index=index: world.send(campaign, {"studying": "no"}, index) for index in range(5)),
        lambda: world.closed(campaign),
    )
    taken = len([one for one in results[:5] if not isinstance(one, Exception)])
    assert not isinstance(results[5], Exception), results[5]
    assert all(isinstance(one, ConflictError) for one in results[:5] if isinstance(one, Exception)), results
    assert len(rows(SurveyAnonymousResponse)) == taken
    assert fresh(campaign).submitted_count == taken
