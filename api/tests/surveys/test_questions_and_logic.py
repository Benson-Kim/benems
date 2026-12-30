from __future__ import annotations

import json
import time
import uuid
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from apps.platform.domain.errors import ValidationError
from apps.publications.domain.disclosure import revealing_combination
from apps.surveys.domain import soundness
from apps.surveys.domain.answers import accept, check_draft
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.errors import InvalidLogicError, LogicTooComplexError, ResultsWithheldError
from apps.surveys.domain.logic import pipe, visible_questions
from apps.surveys.domain.questions import statement_digest
from apps.surveys.domain.results import rounded_count, summarize
from apps.surveys.domain.soundness import problems_of, require_sound
from apps.surveys.services.definitions import DEFINITION, QUESTION

VECTORS = json.loads((Path(soundness.__file__).parent / "fixtures" / "logic_vectors.json").read_text(encoding="utf-8"))
TODAY = date(2026, 3, 1)
FILE = "7b0f4a4e-7c1f-4c52-9d0c-0e6f7f1f0a11"


def options(*ids: str) -> list[dict[str, str]]:
    return [{"id": name, "label": name.capitalize()} for name in ids]


def question(kind: str, **fields: Any) -> dict[str, Any]:
    return {"kind": kind, "id": "q", "label": "A question", **fields}


def survey(*questions: dict[str, Any], **conditions: dict[str, Any]) -> Definition:
    return DEFINITION.validate_python(
        {
            "title": "A survey",
            "questions": questions,
            "rules": [{"question_id": name, "when": when} for name, when in conditions.items()],
        }
    )


def text(name: str, **fields: Any) -> dict[str, Any]:
    return question("short_text", id=name, required=False, **fields)


def codes(definition: Definition) -> list[tuple[str, str]]:
    return [(problem.code, problem.question_id) for problem in problems_of(definition)]


@pytest.mark.parametrize("case", VECTORS["evaluation"], ids=lambda case: case["name"])
def test_shared_vectors_agree_on_what_is_shown(case: dict[str, Any]) -> None:
    definition = DEFINITION.validate_python(VECTORS["definitions"][case["definition"]])
    shown = visible_questions(definition.questions, definition.conditions, case["answers"])
    assert [item.id for item in shown] == case["visible"]
    labels = {item.id: pipe(item.label, shown, case["answers"]) for item in shown}
    assert {name: labels[name] for name in case.get("piped", {})} == case.get("piped", {})


@pytest.mark.parametrize("case", VECTORS["graphs"], ids=lambda case: case["name"])
def test_shared_vectors_agree_on_what_is_wrong_with_the_order(case: dict[str, Any]) -> None:
    definition = DEFINITION.validate_python(VECTORS["definitions"][case["definition"]])
    assert codes(definition) == [(problem["code"], problem["question_id"]) for problem in case["problems"]]


CONSENT = question("consent_acknowledgment", statement_text="We keep your answers.", policy_version="1")
AGREED = {"accepted": True, "statement_sha256": statement_digest("We keep your answers.")}
GRID = question("matrix_grid", rows=options("r1", "r2"), columns=options("c1", "c2"))
SOME = question("multi_select", options=options("a", "b", "c", "none"), max_selected=2, exclusive=["none"])
AMOUNT = question("numeric", min_value="-1", max_value="10.50", scale=2)
DAY = question("date", earliest={"on": "2026-01-01"}, latest={"days_from_today": 0})


@pytest.mark.parametrize(
    ("asked", "given", "kept"),
    [
        (question("single_select", options=options("a", "b")), " a ", "a"),
        (SOME, ["b", "a"], ["a", "b"]),
        (SOME, ["none"], ["none"]),
        (question("likert_scale", min_value=0, max_value=3), "0", "0"),
        (question("likert_scale", allow_na=True), "na", "na"),
        (AMOUNT, "0.1", "0.10"),
        (AMOUNT, "-0", "0.00"),
        (DAY, "2026-03-01", "2026-03-01"),
        (question("short_text"), "=1+1", "=1+1"),
        (question("long_text"), "one\ntwo", "one\ntwo"),
        (GRID, {"r2": "c1"}, {"r2": "c1"}),
        (question("evidence_reference"), [FILE.upper()], [FILE]),
        (CONSENT, AGREED, AGREED),
        (question("short_text"), "  ", None),
        (SOME, [], None),
        (GRID, {}, None),
        (CONSENT, {}, None),
    ],
)
def test_each_kind_of_question_keeps_a_good_answer(asked: dict[str, Any], given: object, kept: object) -> None:
    assert QUESTION.validate_python(asked).clean(given, TODAY) == kept


@pytest.mark.parametrize(
    ("asked", "given"),
    [
        (question("single_select", options=options("a", "b")), "c"),
        (question("single_select", options=options("a", "b")), ["a"]),
        (SOME, ["a", "none"]),
        (SOME, ["a", "b", "c"]),
        (SOME, ["a", "a"]),
        (question("likert_scale"), "0"),
        (question("likert_scale"), "na"),
        (question("likert_scale"), 3),
        (AMOUNT, "0.123"),
        (AMOUNT, "10.51"),
        (AMOUNT, "1e1"),
        (AMOUNT, "NaN"),
        (AMOUNT, "\u0661"),
        (AMOUNT, 1.5),
        (DAY, "2025-12-31"),
        (DAY, "2026-03-02"),
        (DAY, "20260301"),
        (DAY, "2026-02-30"),
        (question("short_text"), "one\ntwo"),
        (question("short_text"), "x" * 281),
        (question("short_text"), "safe\u202etxt"),
        (question("long_text"), "x" * 4001),
        (GRID, {"r3": "c1"}),
        (GRID, {"r1": "c3"}),
        ({**GRID, "require_all_rows": True}, {"r1": "c1"}),
        (question("evidence_reference"), [FILE, str(uuid.UUID(int=1))]),
        (question("evidence_reference"), ["../secret"]),
        (CONSENT, {**AGREED, "accepted": False}),
        (CONSENT, {**AGREED, "statement_sha256": "0" * 64}),
        (CONSENT, {"accepted": True}),
    ],
)
def test_each_kind_of_question_refuses_a_bad_answer(asked: dict[str, Any], given: object) -> None:
    with pytest.raises(ValidationError):
        QUESTION.validate_python(asked).clean(given, TODAY)


@pytest.mark.parametrize(
    ("given", "said"),
    [("2025-12-31", "Enter a date from 01 Jan 2026."), ("2026-03-02", "Enter a date up to 01 Mar 2026.")],
)
def test_a_day_out_of_range_is_refused_with_the_day_as_the_pages_write_it(given: str, said: str) -> None:
    with pytest.raises(ValidationError, match=said):
        QUESTION.validate_python(DAY).clean(given, TODAY)


@pytest.mark.parametrize(
    "asked",
    [
        question("short_text", label="=1+1"),
        question("short_text", label="\t@cmd"),
        question("short_text", label="safe\u202etxt"),
        question("short_text", id="Q 1"),
        question("short_text", max_length=281),
        question("single_select", options=options("a")),
        question("single_select", options=[{"id": "a", "label": "+A"}, {"id": "b", "label": "B"}]),
        question("single_select", options=[{"id": "a", "label": "A"}, {"id": "a", "label": "B"}]),
        question("single_select", options=[{"id": f"o{n}", "label": f"O{n}"} for n in range(51)]),
        question("multi_select", options=options("a", "b"), min_selected=3),
        question("multi_select", options=options("a", "b"), exclusive=["c"]),
        question("likert_scale", min_value=2),
        question("likert_scale", max_value=11),
        question("numeric", min_value="2", max_value="1"),
        question("numeric", min_value="0.5", max_value="1"),
        question("numeric", min_value="0", max_value="1", scale=5),
        question("date", earliest={"on": "2026-02-01"}, latest={"on": "2026-01-01"}),
        question("date", earliest={"on": "2026-02-01", "days_from_today": 1}),
        question("matrix_grid", rows=options("r"), columns=options("c")),
        question("evidence_reference", max_files=6),
        {**CONSENT, "statement_sha256": "0" * 64},
    ],
)
def test_a_malformed_question_is_refused(asked: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        QUESTION.validate_python(asked)


def test_labels_are_composed_and_nothing_counts_towards_eligibility_unless_asked() -> None:
    kept = QUESTION.validate_python(question("short_text", label="Cafe\u0301"))
    assert kept.label == "Caf\u00e9"
    assert kept.eligibility_safe is False


YES_NO = question("single_select", id="a", options=options("yes", "no"))
IS_YES = {"op": "eq", "question": "a", "value": "yes"}


def test_an_answer_to_a_hidden_or_unknown_question_is_refused() -> None:
    definition = survey(YES_NO, text("b"), b=IS_YES)
    assert accept(definition, {"a": "yes", "b": "hello"}, TODAY).text == {"b": "hello"}
    with pytest.raises(ValidationError) as refusal:
        accept(definition, {"a": "no", "b": "hello"}, TODAY)
    assert [item["field"] for item in refusal.value.details["fields"]] == ["b"]
    with pytest.raises(ValidationError):
        accept(definition, {"a": "no", "c": "hello"}, TODAY)
    with pytest.raises(ValidationError):
        accept(definition, {}, TODAY)


def test_a_draft_keeps_unfinished_answers_but_not_unknown_ones() -> None:
    definition = survey(YES_NO, {**AMOUNT, "id": "n"})
    assert check_draft(definition, {"a": None, "n": "99"}, TODAY) == {"n": "99"}
    with pytest.raises(ValidationError):
        check_draft(definition, {"c": "hello"}, TODAY)
    with pytest.raises(ValidationError):
        check_draft(definition, {"n": {"deep": [1]}}, TODAY)


def test_answers_are_kept_apart_by_how_they_are_stored() -> None:
    definition = survey(YES_NO, text("b"), question("evidence_reference", id="f"))
    accepted = accept(definition, {"a": "yes", "b": "hello", "f": [FILE]}, TODAY)
    assert (accepted.structured, accepted.text, accepted.files) == ({"a": "yes"}, {"b": "hello"}, {"f": [FILE]})


def nested(levels: int) -> dict[str, Any]:
    return IS_YES if levels == 1 else {"op": "not", "of": [nested(levels - 1)]}


@pytest.mark.parametrize(
    "when",
    [nested(7), nested(20), {"op": "any", "of": [IS_YES] * 32}],
    ids=["too deep", "far too deep", "too wide"],
)
def test_an_oversized_condition_is_refused(when: dict[str, Any]) -> None:
    with pytest.raises(LogicTooComplexError):
        survey(YES_NO, text("b"), b=when)


@pytest.mark.parametrize(
    "when",
    [
        {"op": "all", "of": []},
        {"op": "not", "of": [IS_YES, IS_YES]},
        {"op": "eq", "question": "a"},
        {"op": "in", "question": "a", "value": "yes"},
        {"op": "is_answered", "question": "a", "value": "yes"},
        {"op": "eq", "value": "yes"},
    ],
)
def test_a_malformed_condition_is_refused(when: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        survey(YES_NO, text("b"), b=when)


def test_an_unknown_operator_never_loads() -> None:
    with pytest.raises(ValueError, match="matches"):
        DEFINITION.validate_python(
            {"title": "T", "questions": [YES_NO], "rules": [{"question_id": "a", "when": {"op": "matches"}}]}
        )


def contains(op: str, *values: str) -> dict[str, Any]:
    return {"op": op, "question": "m", "values": list(values)}


MANY = question("multi_select", id="m", options=options(*(f"o{n}" for n in range(50))))
FEW = question("multi_select", id="m", options=options("a", "b", "c"), max_selected=2)


@pytest.mark.parametrize(
    ("definition", "reachable"),
    [
        (survey(YES_NO, text("b"), b={"op": "all", "of": [IS_YES, {**IS_YES, "value": "no"}]}), False),
        (survey(YES_NO, text("b"), b={"op": "is_not_answered", "question": "a"}), False),
        (survey({**YES_NO, "required": False}, text("b"), b={"op": "is_not_answered", "question": "a"}), True),
        (survey(FEW, text("b"), b=contains("contains_all", "a", "b", "c")), False),
        (survey(FEW, text("b"), b=contains("contains_all", "a", "b")), True),
        (
            survey({**FEW, "exclusive": ["c"]}, text("b"), b=contains("contains_all", "a", "c")),
            False,
        ),
        (survey(MANY, text("b"), b=contains("contains_all", *(f"o{n}" for n in range(50)))), True),
        (
            survey(MANY, text("b"), b={"op": "not", "of": [contains("contains_any", *(f"o{n}" for n in range(49)))]}),
            True,
        ),
        (survey({**AMOUNT, "id": "n"}, text("b"), b={"op": "gt", "question": "n", "value": "10.50"}), False),
        (survey({**AMOUNT, "id": "n"}, text("b"), b={"op": "gt", "question": "n", "value": "10.49"}), True),
        (survey({**DAY, "id": "d"}, text("b"), b={"op": "lt", "question": "d", "value": "2026-01-01"}), False),
        (survey({**DAY, "id": "d"}, text("b"), b={"op": "lte", "question": "d", "value": "2026-01-01"}), True),
        (survey({**CONSENT, "id": "c"}, text("b"), b={"op": "eq", "question": "c", "value": "declined"}), False),
    ],
)
def test_a_question_nobody_could_reach_is_found(definition: Definition, reachable: bool) -> None:
    assert codes(definition) == ([] if reachable else [("never_shown", "b")])


def test_a_question_hidden_by_an_earlier_one_is_found() -> None:
    """The first condition alone could hold, but not once the question it reads has been shown."""
    definition = survey(
        YES_NO,
        question("single_select", id="b", options=options("yes", "no")),
        text("c"),
        b=IS_YES,
        c={"op": "all", "of": [{"op": "is_answered", "question": "b"}, {**IS_YES, "value": "no"}]},
    )
    assert codes(definition) == [("never_shown", "c")]


def test_text_may_only_repeat_an_answer_that_is_always_there() -> None:
    after = text("c", label="You said {{b}}")
    assert codes(survey(YES_NO, text("b"), after, b=IS_YES)) == [("repeated_answer_may_be_hidden", "c")]
    assert codes(survey(YES_NO, text("b"), after, b=IS_YES, c=IS_YES)) == []
    assert codes(survey(YES_NO, text("b"), after, b=IS_YES, c={"op": "is_answered", "question": "b"})) == []


def test_problems_are_reported_together_when_publishing() -> None:
    with pytest.raises(InvalidLogicError) as refusal:
        require_sound(survey())
    assert refusal.value.status_code == 422
    assert refusal.value.details["problems"][0]["code"] == "no_questions"


def costly() -> Definition:
    """Every comparison names other options, so none can be treated alike, and no answer satisfies them all."""
    pairs = [contains("contains_any", f"o{2 * n}", f"o{2 * n + 1}") for n in range(25)]
    return survey({**MANY, "max_selected": 24}, text("b"), b={"op": "all", "of": pairs})


def wide() -> Definition:
    names = [f"a{n}" for n in range(9)]
    return survey(
        *({**YES_NO, "id": name} for name in names),
        *(text(f"b{n}") for n in range(8)),
        text("end"),
        end={"op": "all", "of": [{**IS_YES, "question": name} for name in names]},
    )


def long_chain() -> Definition:
    names = [f"a{n}" for n in range(10)]
    rules = {after: {**IS_YES, "question": before} for before, after in pairwise(names)}
    return survey(*({**YES_NO, "id": name} for name in names), **rules)


@pytest.mark.parametrize("make", [costly, wide, long_chain])
def test_conditions_too_costly_to_check_are_refused_quickly(make: Any) -> None:
    definition = make()
    fastest = float("inf")
    for _ in range(5):
        started = time.perf_counter()
        with pytest.raises(LogicTooComplexError) as refusal:
            require_sound(definition)
        fastest = min(fastest, time.perf_counter() - started)
    assert (refusal.value.status_code, refusal.value.code) == (422, "logic_too_complex")
    assert fastest < 0.05


def test_the_proofs_of_one_version_share_a_limit() -> None:
    """Each condition alone stays inside its own limit."""
    pairs = [contains("contains_any", f"o{2 * n}", f"o{2 * n + 1}") for n in range(5)]
    names = [f"b{n}" for n in range(99)]
    impossible = {"op": "all", "of": pairs}
    definition = survey(
        {**MANY, "max_selected": 4}, *(text(name) for name in names), **dict.fromkeys(names, impossible)
    )
    with pytest.raises(LogicTooComplexError):
        problems_of(definition)


def people(*counts: tuple[str, int]) -> list[dict[str, Any]]:
    return [{"a": option} for option, count in counts for _ in range(count)]


THREE = question("single_select", id="a", options=options("x", "y", "z"), required=False)


def counts_of(definition: Definition, responses: list[dict[str, Any]], limit: int = 5) -> dict[str, Any]:
    return {
        result.question.id: (result.answered, [cell.count for cell in result.cells])
        for result in summarize(definition, responses, limit, anonymous=False)
    }


def test_a_small_count_takes_another_with_it() -> None:
    """With only the small one left out, the total would give it back."""
    assert counts_of(survey(THREE), people(("x", 20), ("y", 8), ("z", 2)))["a"] == (30, [20, None, None])


def test_counts_that_reveal_nobody_are_all_given() -> None:
    assert counts_of(survey(THREE), people(("x", 20), ("y", 8), ("z", 5)))["a"] == (33, [20, 8, 5])


def test_people_who_left_a_question_out_are_not_found_by_subtraction() -> None:
    responses = [*people(("x", 10), ("y", 10)), {}, {}]
    answered, cells = counts_of(survey(THREE), responses)["a"]
    assert answered is None
    assert cells.count(None) >= 1


def test_a_follow_up_does_not_give_back_the_count_that_led_to_it() -> None:
    follow_up = question("single_select", id="b", options=options("x", "y"))
    definition = survey(THREE, follow_up, b={"op": "eq", "question": "a", "value": "z"})
    responses = [*people(("x", 20), ("y", 8)), {"a": "z", "b": "x"}, {"a": "z", "b": "y"}]
    figures = counts_of(definition, responses)
    assert figures["a"] == (30, [20, None, None])
    assert figures["b"] == (None, [None, None])


def test_questions_tied_through_others_reveal_nobody_together() -> None:
    """The third question reads only the second, whose own count is left out because the first would give it back."""
    names = ("a", "b", "c", "d")
    gate, middle, *ends = (
        question("single_select", id=name, options=options("x", "y"), required=False) for name in names
    )
    definition = survey(
        gate,
        middle,
        *ends,
        b={"op": "eq", "question": "a", "value": "x"},
        c={"op": "eq", "question": "b", "value": "x"},
        d={"op": "eq", "question": "b", "value": "y"},
    )
    through_x = [{"a": "x", "b": "x", "c": "x"}] * 6
    through_y = [{"a": "x", "b": "y", "d": "x"}] * 5
    responses = [*through_x, *through_y, {"a": "x"}, *[{"a": "y"}] * 8]
    given = [{str(at) for at in range(len(responses))}]
    for result in summarize(definition, responses, 5, anonymous=False):
        name = result.question.id
        if result.answered is not None:
            given.append({str(at) for at, answers in enumerate(responses) if name in answers})
        for cell in result.cells:
            if cell.count is not None:
                given.append({str(at) for at, answers in enumerate(responses) if answers.get(name) == cell.option_id})
    assert len(given) > 1
    assert revealing_combination(given, 5) is None


def test_people_who_skipped_a_follow_up_are_not_found_through_the_next_one() -> None:
    """Both went to the same people. Nobody may skip the second, so its count says how many skipped the first."""
    age = question("numeric", id="a", min_value="0", max_value="99")
    skippable, asked_of_all = (question("single_select", id=name, options=options("x", "y")) for name in ("b", "c"))
    older = {"op": "gte", "question": "a", "value": "18"}
    definition = survey(age, {**skippable, "required": False}, asked_of_all, b=older, c=older)
    adults = [{"a": "20", "b": "x", "c": "x"}] * 6 + [{"a": "20", "b": "y", "c": "y"}] * 5 + [{"a": "20", "c": "x"}]
    figures = counts_of(definition, [*adults, *[{"a": "10"}] * 8])
    assert figures["a"][0] == 20
    assert figures["c"][0] == 12
    assert figures["b"][0] is None


def test_answers_to_two_follow_ups_of_the_same_people_are_not_compared() -> None:
    """Nothing in the figures says that those who chose one are among those who chose the other."""
    follow_ups = [question("single_select", id=name, options=options("x", "y")) for name in ("b", "c")]
    is_x = {"op": "eq", "question": "a", "value": "x"}
    definition = survey(THREE, *follow_ups, b=is_x, c=is_x)
    asked = (
        [{"a": "x", "b": "x", "c": "x"}] * 6 + [{"a": "x", "b": "y", "c": "x"}] + [{"a": "x", "b": "y", "c": "y"}] * 5
    )
    figures = counts_of(definition, [*asked, *people(("y", 8))])
    assert (figures["b"], figures["c"]) == ((12, [6, 6]), (12, [7, 5]))


def test_a_mean_is_left_out_with_any_count_it_would_give_back() -> None:
    scale = survey(question("likert_scale", id="a", max_value=3))
    even = [{"a": point} for point in "123" for _ in range(5)]
    assert [result.mean for result in summarize(scale, even, 5, anonymous=False)] == ["2.00"]
    assert [result.mean for result in summarize(scale, [*even, {"a": "3"}, {"a": "1"}][3:], 5, anonymous=False)] == [
        None
    ]


def test_nothing_is_given_out_for_too_few_people() -> None:
    with pytest.raises(ResultsWithheldError):
        summarize(survey(THREE), people(("x", 4)), 5, anonymous=False)


def test_counts_still_moving_are_rounded() -> None:
    assert [rounded_count(count) for count in (0, 4, 5, 9, 10, 23)] == ["<5", "<5", "5-9", "5-9", "10-14", "20-24"]
