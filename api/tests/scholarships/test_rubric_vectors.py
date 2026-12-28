"""The rules engine on its own, held to the same vectors as the preview on the staff pages."""

from __future__ import annotations

import ast
import importlib
import json
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.policy import RULES, Action
from apps.platform.domain.errors import ValidationError
from apps.scholarships.adapters.counties import county_code
from apps.scholarships.domain import facts, rubric
from apps.scholarships.domain.facts import (
    FACT_CATALOG,
    Fact,
    FactCategory,
    FactSource,
    UnknownFactError,
    check_attested,
)
from apps.scholarships.domain.rubric import (
    FULL_BPS,
    TIE_BREAKERS,
    MissingPolicy,
    ParameterScore,
    Rubric,
    ScoreReason,
    Standing,
    in_rank_order,
    share_out,
)
from apps.scholarships.services.attestations import VALUE_ROOM
from apps.scholarships.services.contests import REASONS_ROOM
from apps.scholarships.services.evaluations import DETAILS_ROOM, FACTS_ROOM, NONCE_BYTES
from apps.schools.models import School

ROOT = Path(__file__).resolve().parents[3]
VECTORS = json.loads((ROOT / "spec/test-vectors/scholarship-rubric-v1.json").read_text(encoding="utf-8"))
MIGRATION = importlib.import_module("apps.scholarships.migrations.0005_rubric_and_score_rules")


def _named(rows: list[dict[str, Any]]) -> pytest.MarkDecorator:
    return pytest.mark.parametrize("case", rows, ids=lambda row: row["name"])


def test_there_are_enough_cases() -> None:
    assert len(VECTORS["evaluations"]) >= 25


@_named(VECTORS["evaluations"])
def test_an_evaluation_gives_the_agreed_result(case: dict[str, Any]) -> None:
    known = {key: Fact(item["value"], item["verified"]) for key, item in case["facts"].items()}
    result = Rubric.read(case["gates"], case["parameters"]).evaluate(known)
    assert {
        "outcome": result.outcome,
        "reason_codes": list(result.reason_codes),
        "total_score_bps": result.total_score_bps,
        "verified_parameter_count": result.verified_parameter_count,
        "parameter_scores": [score.as_json() for score in result.parameters],
    } == case["expected"]


@_named(VECTORS["invalid"])
def test_unsound_rules_are_refused(case: dict[str, Any]) -> None:
    with pytest.raises(ValidationError) as refused:
        Rubric.read(case["gates"], case["parameters"])
    assert refused.value.code == case["expected_code"]


@_named(VECTORS["rankings"])
def test_equal_scores_are_settled_in_one_order(case: dict[str, Any]) -> None:
    standings = [
        Standing(
            uuid.UUID(row["application_id"]),
            row["total_score_bps"],
            row["verified_parameter_count"],
            datetime.fromisoformat(row["submitted_at"]),
        )
        for row in case["standings"]
    ]
    assert [str(one.application_id) for one in in_rank_order(standings)] == case["expected_order"]


def test_shared_out_weights_always_add_up() -> None:
    for count in range(1, 21):
        for step in range(1, 40):
            weights = {f"p{index:02d}": 1 + index * step for index in range(count)}
            shared = share_out(weights)
            assert sum(shared.values()) == FULL_BPS
            total = sum(weights.values())
            for name, weight in weights.items():
                assert 0 <= shared[name] * total - weight * FULL_BPS + total <= 2 * total


def test_the_vectors_carry_the_catalog() -> None:
    listed = [{"key": key, **spec} for key, spec in VECTORS["facts"].items()]
    assert listed == [{**asdict(spec), "allowed": list(spec.allowed)} for spec in FACT_CATALOG.values()]


def test_no_fact_comes_from_a_safeguarding_concern() -> None:
    words = " ".join(
        f"{spec.key} {spec.label} {spec.category} {' '.join(spec.allowed)}" for spec in FACT_CATALOG.values()
    )
    assert not [theme for theme in facts.FORBIDDEN_THEMES if theme in words.lower()]


def test_there_is_room_for_the_most_a_result_can_say() -> None:
    """Everything sealed about a result is as long for everyone, so its length tells nothing."""
    longest = ParameterScore("x" * 32, FULL_BPS, FULL_BPS, MissingPolicy.PROPORTIONAL_RENORMALIZE, ScoreReason.MISSING)
    reasons = [f"{key}:{reason}" for key in FACT_CATALOG for reason in ("NOT_MET", "MISSING")]
    details = {"reasons": reasons, "scores": [longest.as_json()] * rubric.MAX_PARAMETERS, "padding": ""}
    values = {key: {"value": "x" * facts.MAX_CODED_LENGTH, "verified": False} for key in FACT_CATALOG}
    kept = {"facts": values, "hash_nonce": "0" * 2 * NONCE_BYTES, "padding": ""}
    asked = {"reasons": [category.value for category in FactCategory], "padding": ""}
    attested = {"value": "x" * facts.MAX_CODED_LENGTH, "padding": ""}
    assert len(json.dumps(attested)) <= VALUE_ROOM
    assert len(json.dumps(details)) <= DETAILS_ROOM
    assert len(json.dumps(kept)) <= FACTS_ROOM
    assert len(json.dumps(asked)) <= REASONS_ROOM


def test_the_database_holds_the_same_lists() -> None:
    assert sorted(FACT_CATALOG) == list(MIGRATION.FACT_KEYS)
    assert json.loads(MIGRATION.TIE_BREAKERS) == list(TIE_BREAKERS)
    assert MIGRATION.MAX_CODED_LENGTH == facts.MAX_CODED_LENGTH
    assert set(MIGRATION.ANSWERERS) == {role.value for role in RULES[Action.SCHOLARSHIP_RECONSIDER].roles}
    attestable = {spec.key: spec for spec in FACT_CATALOG.values() if spec.is_attestable}
    assert {row[0] for row in MIGRATION.ATTESTABLE} == set(attestable)
    for key, kind, least, most, allowed in MIGRATION.ATTESTABLE:
        spec = attestable[key]
        assert (kind, least, most, allowed) == (spec.type.value, spec.minimum, spec.maximum, spec.allowed)


@pytest.mark.parametrize(
    ("key", "model", "field"),
    [
        ("beneficiary.stage", Beneficiary, "stage"),
        ("beneficiary.status", Beneficiary, "status"),
        ("school.school_type", School, "category"),
    ],
)
def test_the_catalog_lists_every_value_a_record_can_hold(key: str, model: Any, field: str) -> None:
    assert set(FACT_CATALOG[key].allowed) == {value for value, _ in model._meta.get_field(field).flatchoices}


def test_only_listed_facts_are_attested_with_listed_values() -> None:
    assert check_attested("attestation.fee_need_band", "full").is_attestable
    for key, value in (
        ("beneficiary.stage", "Graduate"),
        ("attestation.fee_need_band", "enormous"),
        ("attestation.admission_confirmed", 1),
        ("attestation.community_service_hours", True),
        ("attestation.community_service_hours", 5001),
    ):
        with pytest.raises(ValidationError):
            check_attested(key, value)
    with pytest.raises(UnknownFactError):
        check_attested("attestation.welfare_flag", True)
    # A value has to fit the space the database gives it, quotation marks included.
    assert all(
        len(json.dumps(value)) <= facts.MAX_CODED_LENGTH
        for spec in FACT_CATALOG.values()
        if spec.is_attestable
        for value in (spec.allowed or (spec.maximum,))
    )


def test_self_reported_facts_are_marked_as_such() -> None:
    survey = [spec for spec in FACT_CATALOG.values() if spec.key.startswith(facts.SURVEY_PREFIX)]
    assert survey
    assert {spec.source for spec in survey} == {FactSource.SELF_REPORTED}
    assert all(spec.source == FactSource.VERIFIED for spec in FACT_CATALOG.values() if spec not in survey)


def test_a_county_is_recognized_by_name_and_never_guessed() -> None:
    codes = [county_code(name) for name in VECTORS["counties"]]
    assert codes == list(facts.COUNTY_CODES)
    assert [county_code(name) for name in ("Mombasa", "nairobi city", "Murang'a County", "HOMA-BAY")] == [
        "001",
        "047",
        "021",
        "043",
    ]
    assert county_code("Lakeside") is None
    assert county_code("") is None


def test_the_engine_uses_no_fractions_and_runs_no_text() -> None:
    tree = ast.parse(Path(rubric.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        assert not (isinstance(node, ast.Constant) and isinstance(node.value, float))
        assert not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div))
        assert not (isinstance(node, ast.Name) and node.id in {"eval", "exec", "compile", "float"})
