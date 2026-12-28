"""Numbers of the system that a survey's text names, such as {awarded_students}."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest
from django.db import transaction

from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.enums import CampaignMode
from apps.surveys.domain.figures import Figure, register_figure, unregister_figure
from apps.surveys.domain.soundness import problems_of
from apps.surveys.models import SurveyCampaign
from apps.surveys.services import campaigns, portal, results
from apps.surveys.services.context import Scope
from apps.surveys.services.definitions import DEFINITION
from tests.people import signed_in
from tests.surveys.support import World, at, choice, fresh, rows, words

pytestmark = pytest.mark.django_db
KEY = "helped_people"


class Counted:
    people = 1234


@pytest.fixture
def counted() -> Iterator[Counted]:
    number = Counted()
    register_figure(Figure(KEY, "People helped", lambda now: number.people))
    yield number
    unregister_figure(KEY)


def survey(introduction: str = "", **question: object) -> Definition:
    asked = {**choice("studying"), **question}
    return DEFINITION.validate_python({"title": "Check-in", "introduction": introduction, "questions": [asked]})


NAMED = survey(f"We help {{{KEY}}} people.", label=f"Are you one of the {{{KEY}}}?", help_text=f"All {{{KEY}}} count.")


def read(world: World, row: SurveyCampaign) -> Definition:
    return portal.get_own_survey(world.graduates[0][0], world.assignment(row).pk, now=world.now).definition


def test_the_number_is_written_into_the_introduction_the_question_and_its_help(world: World, counted: Counted) -> None:
    shown = read(world, world.opened(NAMED))
    assert shown.introduction == "We help 1,234 people."
    assert shown.questions[0].label == "Are you one of the 1,234?"
    assert shown.questions[0].help_text == "All 1,234 count."


def test_a_campaign_keeps_the_number_it_opened_with(world: World, counted: Counted) -> None:
    first = world.opened(NAMED, min_k_anonymity=1)
    world.send(first, {"studying": "yes"})
    counted.people = 2000
    second = world.opened(NAMED)
    assert read(world, first).introduction == "We help 1,234 people."
    assert read(world, second).introduction == "We help 2,000 people."
    label = results.campaign_results(world.coordinator, first.pk, now=world.now).questions[0].question.label
    assert label == "Are you one of the 1,234?"


@pytest.mark.parametrize(("people", "words_shown"), [(0, "fewer than 5"), (4, "fewer than 5"), (5, "5")])
def test_a_handful_of_people_is_never_given_as_a_number(
    world: World, counted: Counted, people: int, words_shown: str
) -> None:
    counted.people = people
    assert read(world, world.opened(NAMED)).introduction == f"We help {words_shown} people."


def test_an_answer_that_looks_like_a_figure_stays_as_typed(world: World, counted: Counted) -> None:
    row = world.opened(DEFINITION.validate_python({"title": "Check-in", "questions": [words("story")]}))
    typed = f"I wrote {{{KEY}}} myself"
    assert world.save(row, {"story": typed}).answers == {"story": typed}


@pytest.mark.parametrize("name", ["nothing_like_it", "Helped_People", f" {KEY} ", "helped people"])
def test_a_name_the_system_does_not_know_stops_publishing(counted: Counted, name: str) -> None:
    found = problems_of(survey(f"We help {{{name}}} people."))
    assert [(problem.code, problem.question_id) for problem in found] == [("unknown_figure", "")]
    found = problems_of(survey(label=f"One of {{{name}}}?"))
    assert [(problem.code, problem.question_id) for problem in found] == [("unknown_figure", "studying")]


def test_a_figure_is_refused_where_it_would_not_be_filled_in(counted: Counted) -> None:
    options = [{"id": "yes", "label": f"One of {{{KEY}}}"}, {"id": "no", "label": "No {opinion}"}]
    assert [problem.code for problem in problems_of(survey(options=options))] == ["figure_not_allowed"]
    assert problems_of(NAMED) == ()


def test_double_braces_still_repeat_an_answer(counted: Counted) -> None:
    asked = [choice("studying"), choice("course", "arts", "science", label="You said {{studying}}. Which course?")]
    assert problems_of(DEFINITION.validate_python({"title": "Check-in", "questions": asked})) == ()


@pytest.mark.parametrize("text", [f"We help {{{{{KEY}}}}} people.", "Hello {{studying}}", "Hello }}"])
def test_double_braces_stop_publishing_where_no_answer_can_be_repeated(counted: Counted, text: str) -> None:
    for definition in (survey(text), replace(survey(), title=text)):
        assert [(problem.code, problem.question_id) for problem in problems_of(definition)] == [("stray_braces", "")]


def test_a_campaign_is_not_made_with_a_figure_that_is_gone(world: World, counted: Counted) -> None:
    version = world.published(NAMED)
    unregister_figure(KEY)
    terms = campaigns.Terms("Yearly check-in", CampaignMode.IDENTIFIED, 5, world.today)
    with pytest.raises(ConflictError, match=KEY):
        campaigns.create_campaign(
            world.coordinator,
            instrument_id=version.instrument_id,
            template_version=version.template_version,
            terms=terms,
            scope=Scope(),
            now=world.now,
        )
    assert rows(SurveyCampaign, instrument_id=version.instrument_id) == []


def test_the_title_of_a_campaign_takes_no_figure(world: World, counted: Counted) -> None:
    title = f"For our {{{KEY}}} people"
    with pytest.raises(ValidationError, match=KEY):
        world.campaign(title=title)
    row = world.campaign(title="For our {other} people")
    with pytest.raises(ValidationError, match=KEY):
        campaigns.update_campaign(world.coordinator, row.pk, {"title": title}, expected=at(row.version), now=world.now)
    assert fresh(row).title == "For our {other} people"


def test_a_campaign_does_not_open_with_a_figure_that_is_gone(world: World, counted: Counted) -> None:
    row = world.campaign(NAMED)
    unregister_figure(KEY)
    with pytest.raises(ConflictError, match=KEY):
        campaigns.open_campaign(
            world.coordinator,
            row.pk,
            [person.pk for _, person in world.people(1)],
            expected=at(row.version),
            now=world.now,
        )
    assert fresh(row).status == "draft"


@pytest.mark.production_database
def test_the_numbers_of_an_open_campaign_never_change(world: World, counted: Counted) -> None:
    opened, waiting = world.opened(NAMED), world.campaign(NAMED)
    for row in (opened, waiting):
        with pytest.raises(Exception, match=r"surveys_|terms"), transaction.atomic(), rls_transaction(SYSTEM_CONTEXT):
            SurveyCampaign.objects.filter(pk=row.pk).update(figures={KEY: "9"}, version=row.version + 1)


def test_people_who_see_surveys_read_the_list_of_figures(world: World, counted: Counted) -> None:
    path = "/api/v1/survey-builder/figures"
    listed = signed_in(world.coordinator).get(path)
    assert listed.status_code == 200
    items = {item["key"]: item for item in listed.json()["items"]}
    assert items[KEY] == {"key": KEY, "label": "People helped", "words": "1,234"}
    assert items["awarded_students"]["words"] == "fewer than 5"
    world.people(1)
    assert signed_in(world.graduates[0][0]).get(path).status_code == 403


def test_a_survey_gives_the_number_of_supported_graduates(world: World) -> None:
    row = world.opened(survey("We support {awarded_students} graduates with scholarships."))
    assert read(world, row).introduction == "We support fewer than 5 graduates with scholarships."
