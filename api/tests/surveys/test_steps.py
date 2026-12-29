"""Surveys whose questions are shown a few at a time."""

from __future__ import annotations

import pytest

from apps.platform.domain.errors import ValidationError
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.limits import MAX_STEP_TITLE, MAX_STEPS_PER_VERSION
from apps.surveys.domain.soundness import problems_of
from apps.surveys.services import instruments, portal
from apps.surveys.services.definitions import DEFINITION
from tests.surveys.support import World, at, choice, fresh


def survey(*starts: str, titles: str = "Part") -> Definition:
    steps = [{"title": f"{titles} {number}", "first_question": start} for number, start in enumerate(starts, 1)]
    questions = [choice(f"q{number}") for number in range(1, MAX_STEPS_PER_VERSION + 3)]
    return DEFINITION.validate_python({"title": "Check-in", "questions": questions, "steps": steps})


def test_a_survey_without_steps_is_one_page() -> None:
    assert survey().steps == ()


def test_steps_start_where_the_author_says() -> None:
    found = survey("q1", "q4", titles="  Part")
    assert [(step.title, step.first_question) for step in found.steps] == [("Part 1", "q1"), ("Part 2", "q4")]
    assert problems_of(found) == ()


@pytest.mark.parametrize(
    "starts",
    [
        ("q2",),
        ("q1", "q1"),
        ("q1", "q5", "q3"),
        ("q1", "gone"),
        ("gone",),
        tuple(f"q{number}" for number in range(1, MAX_STEPS_PER_VERSION + 2)),
    ],
)
def test_steps_that_do_not_fit_the_questions_are_refused(starts: tuple[str, ...]) -> None:
    with pytest.raises(ValidationError, match="step"):
        survey(*starts)


def test_a_survey_without_questions_has_no_steps() -> None:
    with pytest.raises(ValidationError, match="step"):
        DEFINITION.validate_python({"title": "Check-in", "steps": [{"title": "Part", "first_question": "q1"}]})


@pytest.mark.parametrize("title", ["", "  ", "x" * (MAX_STEP_TITLE + 1)])
def test_a_step_needs_a_short_title(title: str) -> None:
    with pytest.raises(ValidationError, match="title of a step"):
        DEFINITION.validate_python(
            {"title": "Check-in", "questions": [choice("q1")], "steps": [{"title": title, "first_question": "q1"}]}
        )


def test_the_title_of_a_step_takes_no_figure() -> None:
    found = problems_of(survey("q1", titles="All {awarded_students}"))
    assert [(problem.code, problem.question_id) for problem in found] == [("figure_not_allowed", "")]


@pytest.mark.django_db
def test_steps_are_kept_and_reach_the_people_who_answer(world: World) -> None:
    content = survey("q1", "q4")
    made = world.template(content)
    saved = instruments.save_draft(
        world.coordinator, made.row.pk, survey("q1", "q3"), expected=at(made.row.version), now=world.now
    )
    kept = DEFINITION.validate_python(fresh(saved.versions[0]).definition)
    assert [step.first_question for step in kept.steps] == ["q1", "q3"]
    row = world.opened(content)
    shown = portal.get_own_survey(world.graduates[0][0], world.assignment(row).pk, now=world.now).definition
    assert shown.steps == content.steps


@pytest.mark.django_db
def test_a_survey_without_steps_is_stored_as_before_there_were_any(world: World) -> None:
    made = world.template(survey("q1"))
    assert "steps" in fresh(made.versions[0]).definition
    saved = instruments.save_draft(
        world.coordinator, made.row.pk, survey(), expected=at(made.row.version), now=world.now
    )
    kept = fresh(saved.versions[0]).definition
    assert "steps" not in kept
    assert DEFINITION.validate_python(kept) == survey()
