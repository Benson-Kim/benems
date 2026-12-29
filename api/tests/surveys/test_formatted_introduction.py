"""An introduction with headings, lists, bold and links, beside the plain ones."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError as ShapeError

from apps.platform.domain.errors import ConflictError, ValidationError
from apps.surveys.domain import rich_text
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.enums import CampaignMode
from apps.surveys.domain.figures import (
    Figure,
    fill_runs,
    filled,
    mentioned_in,
    register_figure,
    unregister_figure,
)
from apps.surveys.domain.limits import MAX_LINKED_RUNS, MAX_STATEMENT, MAX_TEXT_LINES
from apps.surveys.domain.rich_text import RichText, TextRun, is_allowed_link
from apps.surveys.domain.soundness import problems_of
from apps.surveys.services import campaigns, portal
from apps.surveys.services.context import Scope
from apps.surveys.services.definitions import DEFINITION
from tests.people import signed_in
from tests.surveys.support import World, at, choice
from tests.surveys.test_survey_api import BUILDER, call

VECTORS = json.loads(
    (Path(rich_text.__file__).parent / "fixtures" / "rich_text_vectors.json").read_text(encoding="utf-8")
)


def paragraph(*runs: dict[str, Any] | str) -> dict[str, Any]:
    return {"kind": "paragraph", "runs": [{"text": run} if isinstance(run, str) else run for run in runs]}


def bullets(*items: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"kind": "list", "items": list(items), **extra}


def item(text: str, *lists: dict[str, Any]) -> dict[str, Any]:
    return {"runs": [{"text": text}], "lists": list(lists)}


def survey(*blocks: Any) -> Definition:
    return DEFINITION.validate_python(
        {"title": "Check-in", "introduction": {"blocks": list(blocks)}, "questions": [choice("studying")]}
    )


def nested(levels: int) -> dict[str, Any]:
    inner = bullets(item("deepest"))
    for _ in range(levels - 1):
        inner = bullets(item("outer", inner))
    return inner


FULL = [
    {"kind": "heading", "level": 2, "runs": [{"text": "Welcome"}]},
    paragraph("We help ", {"text": "{awarded_students}", "bold": True}, " graduates.\nThank you."),
    bullets(
        item("Read {awarded_students} times", bullets(item("Slowly"))),
        {"runs": [{"text": "Ask us", "link": "mailto:help@example.org", "italic": True}]},
        ordered=True,
        start=3,
    ),
]


@pytest.mark.parametrize("address", VECTORS["links"]["allowed"])
def test_a_web_or_email_address_can_be_linked(address: str) -> None:
    assert is_allowed_link(address)
    assert TextRun(text="here", link=address).link == address


@pytest.mark.parametrize("address", VECTORS["links"]["refused"])
def test_any_other_address_is_refused(address: str) -> None:
    with pytest.raises(ValidationError):
        TextRun(text="here", link=address)


@pytest.mark.parametrize("case", VECTORS["figures"], ids=lambda case: case["name"])
def test_a_figure_is_filled_in_whatever_its_formatting(case: dict[str, Any]) -> None:
    runs = tuple(TextRun(**run) for run in case["runs"])
    assert fill_runs(runs, VECTORS["words"]) == tuple(TextRun(**run) for run in case["filled"])


def test_a_document_is_kept_as_it_was_written() -> None:
    kept = DEFINITION.dump_python(survey(*FULL), mode="json")
    assert DEFINITION.dump_python(DEFINITION.validate_python(kept), mode="json") == kept
    heading, words, steps = kept["introduction"]["blocks"]
    assert (heading["kind"], heading["level"]) == ("heading", 2)
    assert words["runs"][1] == {"text": "{awarded_students}", "bold": True, "italic": False, "link": ""}
    assert (steps["ordered"], steps["start"], len(steps["items"])) == (True, 3, 2)
    assert steps["items"][0]["lists"][0]["items"][0]["runs"][0]["text"] == "Slowly"


@pytest.mark.parametrize("text", ["", "Two minutes.\n\nThank you.\n  1. First"])
def test_plain_text_stays_plain_text(text: str) -> None:
    kept = DEFINITION.validate_python({"title": "Check-in", "introduction": text})
    assert DEFINITION.dump_python(kept, mode="json")["introduction"] == text


@pytest.mark.parametrize(
    "block",
    [
        {"kind": "image", "src": "https://example.org/a.png"},
        {"kind": "html", "runs": [{"text": "<b>Hi</b>"}]},
        {"kind": "heading", "level": 1, "runs": [{"text": "Hi"}]},
        {"kind": "heading", "level": 4, "runs": [{"text": "Hi"}]},
        {"kind": "paragraph", "runs": [{"text": "Hi"}], "style": "color:red"},
        paragraph({"text": "Hi", "underline": True}),
        paragraph({"text": "Hi", "onclick": "run()"}),
        paragraph({"text": 5}),
        bullets({"runs": [], "blocks": [paragraph("Hi")]}),
        bullets({"runs": [], "lists": [paragraph("Hi")]}),
        "Hi",
    ],
)
def test_anything_else_in_a_document_is_refused(block: Any) -> None:
    with pytest.raises(ShapeError):
        survey(block)


@pytest.mark.parametrize(
    "blocks",
    [
        [nested(4)],
        [bullets()],
        [bullets(item("one"), ordered=True, start=0)],
        [bullets(item("one"), ordered=True, start=1000)],
        [paragraph("")],
        [paragraph("a" * (MAX_STATEMENT + 1))],
        [paragraph("a" * 3000), paragraph("a" * 1000)],
        [paragraph()] * (MAX_TEXT_LINES + 1),
        [paragraph("a", *[{"text": "a", "link": "https://example.org"}] * (MAX_LINKED_RUNS + 1))],
        [paragraph("shown\u202ehidden")],
        [paragraph("Sum: ", "1"), paragraph("=1+1")],
        [bullets(item("fine", bullets(item("@name"))))],
        [paragraph("fine\n", {"text": "+1", "bold": True})],
    ],
)
def test_a_document_that_is_too_large_or_not_plain_to_read_is_refused(blocks: list[Any]) -> None:
    with pytest.raises(ValidationError):
        survey(*blocks)


def test_a_document_at_the_limits_is_kept() -> None:
    assert len(survey(nested(3), paragraph("a" * 3900)).introduction_lines) == 4
    assert isinstance(survey(*[paragraph()] * (MAX_TEXT_LINES - 1), paragraph("a")).introduction, RichText)


@pytest.mark.parametrize("blocks", [[], [paragraph()], [paragraph(" "), bullets({"runs": []})]])
def test_a_document_without_words_is_no_introduction(blocks: list[Any]) -> None:
    assert survey(*blocks).introduction == ""


def test_figures_are_found_and_filled_in_headings_bold_text_and_lists() -> None:
    assert mentioned_in(survey(*FULL)) == ["awarded_students"]
    assert problems_of(survey(*FULL)) == ()
    assert filled(survey(*FULL), {"awarded_students": "12"}).introduction_lines == [
        "Welcome",
        "We help 12 graduates.\nThank you.",
        "Read 12 times",
        "Slowly",
        "Ask us",
    ]


def test_an_unknown_figure_in_a_list_stops_publishing_even_when_half_of_it_is_bold() -> None:
    split = {"runs": [{"text": "Not {nothing_"}, {"text": "like_it}", "bold": True}]}
    found = problems_of(survey(bullets(item("Fine", bullets(split)))))
    assert [(problem.code, problem.question_id) for problem in found] == [("unknown_figure", "")]
    assert "{nothing_like_it}" in found[0].message


@pytest.mark.django_db
def test_a_graduate_reads_the_formatted_text_with_its_figures(world: World) -> None:
    opened = world.opened(survey(*FULL))
    graduate = world.graduates[0][0]
    path = f"/api/v1/portal/surveys/{world.assignment(opened).pk}"
    shown = portal.get_own_survey(graduate, world.assignment(opened).pk, now=world.now).definition
    assert shown.introduction_lines[2] == "Read fewer than 5 times"
    sent = signed_in(graduate).get(path)
    assert sent.status_code == 200, sent.content
    words = sent.json()["definition"]["introduction"]["blocks"][1]["runs"][1]
    assert words == {"text": "fewer than 5", "bold": True, "italic": False, "link": ""}


def test_spaces_at_the_ends_count_towards_the_length() -> None:
    kept = survey(paragraph(f"  {'a' * (MAX_STATEMENT - 4)}  "))
    assert len(kept.introduction_lines[0]) == MAX_STATEMENT
    for text in (f"a{' ' * MAX_STATEMENT}", f"{' ' * MAX_STATEMENT}a"):
        with pytest.raises(ValidationError, match="at most"):
            survey(paragraph(text))


@pytest.mark.django_db
def test_an_author_saves_formatted_text_and_reads_it_back(world: World) -> None:
    office = signed_in(world.coordinator)
    good = DEFINITION.dump_python(survey(*FULL), mode="json")
    made = call(office, "POST", f"{BUILDER}/instruments", {"code": "FORMATTED", "definition": good}, status=201).json()
    version = f"{BUILDER}/instruments/{made['id']}/versions/{made['versions'][0]['id']}"
    assert call(office, "GET", version).json()["definition"] == good


@pytest.mark.django_db
@pytest.mark.parametrize(
    "block", [paragraph({"text": "here", "link": "javascript:alert(1)"}), {"kind": "image", "src": "a"}, nested(40)]
)
def test_the_api_refuses_what_a_document_cannot_hold(world: World, block: dict[str, Any]) -> None:
    content = {"title": "Check-in", "introduction": {"blocks": [block]}}
    call(signed_in(world.coordinator), "POST", f"{BUILDER}/validate", {"definition": content}, status=400)


@pytest.mark.django_db
def test_a_campaign_does_not_open_when_its_formatted_text_names_a_figure_that_is_gone(world: World) -> None:
    register_figure(Figure("passing", "Passing", lambda now: 9))
    try:
        world.people(1)
        row = world.campaign(survey(bullets(item("We help {passing}"))))
    finally:
        unregister_figure("passing")
    people = [person.pk for _, person in world.graduates]
    with pytest.raises(ConflictError, match="passing"):
        campaigns.open_campaign(world.coordinator, row.pk, people, expected=at(row.version), now=world.now)


@pytest.mark.django_db
def test_a_campaign_is_not_made_when_its_formatted_text_names_a_figure_that_is_gone(world: World) -> None:
    register_figure(Figure("passing", "Passing", lambda now: 9))
    try:
        version = world.published(survey(paragraph("We help {pass", {"text": "ing}", "bold": True})))
    finally:
        unregister_figure("passing")
    with pytest.raises(ConflictError, match="passing"):
        campaigns.create_campaign(
            world.coordinator,
            instrument_id=version.instrument_id,
            template_version=version.template_version,
            terms=campaigns.Terms("Yearly check-in", CampaignMode.IDENTIFIED, 5, world.today),
            scope=Scope(),
            now=world.now,
        )
