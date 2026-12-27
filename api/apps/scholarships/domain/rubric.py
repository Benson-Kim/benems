"""Works out whether an applicant is eligible and how many points they have, from facts and one frozen set of rules.

The same facts and rules always give the same answer: everything is counted in whole basis points, and nothing here
reads a clock or a database. The staff pages preview rules with their own copy of this arithmetic, and both are held
to the vectors in ``spec/test-vectors/scholarship-rubric-v1.json``.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from apps.platform.domain.errors import ValidationError
from apps.scholarships.domain.facts import Fact, Facts, FactSource, FactSpec, FactType, FactValue, spec_of

FULL_BPS = 10_000
MAX_DEPTH = 6
MAX_NODES = 64
MAX_PARAMETERS = 20
MAX_STEPS = 32
MAX_LABEL = 80
MIN_JUSTIFICATION = 10
MAX_JUSTIFICATION = 500
# The one order ranked applications are ever put in.
TIE_BREAKERS = ("total_score_bps:desc", "verified_parameter_count:desc", "submitted_at:asc", "application_id:asc")

type Json = Mapping[str, Any]


class InvalidRubricError(ValidationError):
    code = "invalid_rubric"
    default_message = "These rules are not valid."

    def __init__(self, message: str, at: str) -> None:
        super().__init__(message, details={"at": at})


class GateOutcome(StrEnum):
    ELIGIBLE = "ELIGIBLE"
    INELIGIBLE = "INELIGIBLE"
    NEEDS_VERIFICATION = "NEEDS_VERIFICATION"


class MissingPolicy(StrEnum):
    REQUIRE_VERIFICATION = "REQUIRE_VERIFICATION"
    PROPORTIONAL_RENORMALIZE = "PROPORTIONAL_RENORMALIZE"
    ZERO_POINTS = "ZERO_POINTS"


class ScorerKind(StrEnum):
    BAND_TABLE = "band_table"
    PIECEWISE_LINEAR_INT = "piecewise_linear_int"
    ENUM_POINTS = "enum_points"
    BOOLEAN_POINTS = "boolean_points"


class ScoreReason(StrEnum):
    SCORED = "SCORED"
    MISSING = "MISSING"


class GateReason(StrEnum):
    NOT_MET = "NOT_MET"
    MISSING = "MISSING"


# --- Reading rules --------------------------------------------------------------------------------


def _object(raw: object, at: str, required: set[str], optional: Iterable[str] = ()) -> Json:
    if not isinstance(raw, Mapping):
        raise InvalidRubricError("Expected an object.", at)
    if not required <= raw.keys() or not raw.keys() <= required | set(optional):
        raise InvalidRubricError(f"Give exactly these fields: {', '.join(sorted(required))}.", at)
    return raw


def _list(raw: object, at: str, least: int, most: int) -> Sequence[Any]:
    if not isinstance(raw, list | tuple) or not least <= len(raw) <= most:
        raise InvalidRubricError(f"List {least} to {most} items.", at)
    return raw


def _whole(raw: object, at: str, least: int, most: int) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool) or not least <= raw <= most:
        raise InvalidRubricError(f"Give a whole number from {least} to {most}.", at)
    return raw


def _text(raw: object, at: str, least: int, most: int) -> str:
    text = raw.strip() if isinstance(raw, str) else ""
    if not least <= len(text) <= most:
        raise InvalidRubricError(f"Give {least} to {most} characters.", at)
    return text


def _points(raw: object, at: str) -> int:
    return _whole(raw, at, 0, FULL_BPS)


def _member[E: StrEnum](kind: type[E], raw: object, at: str) -> E:
    if not isinstance(raw, str) or raw not in kind:
        raise InvalidRubricError(f"Choose one of: {', '.join(kind)}.", at)
    return kind(raw)


def _name(raw: object, at: str) -> str:
    text = raw if isinstance(raw, str) else ""
    plain = text.isascii() and text.replace("_", "a").isalnum() and text == text.lower()
    if not plain or not text[0].isalpha() or len(text) > 32:
        raise InvalidRubricError(
            "A parameter id starts with a letter and has lower-case letters, digits and underscores, 32 at most.", at
        )
    return text


def _value(spec: FactSpec, raw: object, at: str) -> FactValue:
    if not isinstance(raw, bool | int | str) or not spec.accepts(raw):
        raise InvalidRubricError(f"{spec.label}: this value is not one the catalog allows.", at)
    return raw


# --- The gate -------------------------------------------------------------------------------------


class _Op(StrEnum):
    AND = "and"
    OR = "or"
    NOT = "not"
    EQ = "eq"
    NEQ = "neq"
    IN = "in"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    EXISTS = "exists"
    IS_VERIFIED = "is_verified"


_ORDERED = frozenset({_Op.GT, _Op.GTE, _Op.LT, _Op.LTE})


@dataclass(frozen=True, slots=True)
class _Verdict:
    """``holds`` is None when it cannot be known yet. ``because`` names the facts that keep it from holding."""

    holds: bool | None
    because: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class _Leaf:
    op: _Op
    spec: FactSpec
    values: tuple[FactValue, ...] = ()

    def _compare(self, actual: FactValue) -> bool:
        if self.op == _Op.NEQ:
            return actual != self.values[0]
        if self.op in _ORDERED:
            left, right = int(actual), int(self.values[0])
            return {
                _Op.GT: left > right,
                _Op.GTE: left >= right,
                _Op.LT: left < right,
                _Op.LTE: left <= right,
            }[self.op]
        return actual in self.values

    def judge(self, facts: Facts) -> _Verdict:
        fact = facts.get(self.spec.key)
        if self.op == _Op.EXISTS:
            holds: bool | None = fact is not None
        elif self.op == _Op.IS_VERIFIED:
            holds = fact is not None and fact.is_verified
        else:
            holds = None if fact is None else self._compare(fact.value)
        reason = GateReason.MISSING if fact is None else GateReason.NOT_MET
        return _Verdict(holds, (f"{self.spec.key}:{reason}",))


@dataclass(frozen=True, slots=True)
class _Branch:
    op: _Op
    parts: tuple[_Branch | _Leaf, ...]

    def judge(self, facts: Facts) -> _Verdict:
        verdicts = [part.judge(facts) for part in self.parts]
        if self.op == _Op.NOT:
            inner = verdicts[0]
            return _Verdict(None if inner.holds is None else not inner.holds, inner.because)
        settles = self.op == _Op.OR
        if any(verdict.holds is settles for verdict in verdicts):
            holds: bool | None = settles
        elif any(verdict.holds is None for verdict in verdicts):
            holds = None
        else:
            holds = not settles
        # Only the parts that share the outcome explain it.
        return _Verdict(
            holds, tuple(code for verdict in verdicts if verdict.holds is holds for code in verdict.because)
        )


class _GateReader:
    def __init__(self) -> None:
        self._nodes = 0

    def read(self, raw: object, at: str, depth: int = 1) -> _Branch | _Leaf:
        self._nodes += 1
        if depth > MAX_DEPTH:
            raise InvalidRubricError(f"Nest conditions at most {MAX_DEPTH} deep.", at)
        if self._nodes > MAX_NODES:
            raise InvalidRubricError(f"Use at most {MAX_NODES} conditions.", at)
        op = _member(_Op, raw.get("op") if isinstance(raw, Mapping) else None, at)
        if op in (_Op.AND, _Op.OR):
            args = _list(_object(raw, at, {"op", "args"})["args"], at, 1, MAX_NODES)
            return _Branch(op, tuple(self.read(arg, f"{at}.args[{i}]", depth + 1) for i, arg in enumerate(args)))
        if op == _Op.NOT:
            return _Branch(op, (self.read(_object(raw, at, {"op", "arg"})["arg"], f"{at}.arg", depth + 1),))
        return self._leaf(op, raw, at)

    def _leaf(self, op: _Op, raw: object, at: str) -> _Leaf:
        if op in (_Op.EXISTS, _Op.IS_VERIFIED):
            return _Leaf(op, spec_of(_object(raw, at, {"op", "fact"})["fact"]))
        if op == _Op.IN:
            node = _object(raw, at, {"op", "fact", "values"})
            spec = spec_of(node["fact"])
            listed = tuple(_value(spec, value, at) for value in _list(node["values"], at, 1, MAX_NODES))
            if len(set(listed)) != len(listed):
                raise InvalidRubricError("List each value once.", at)
            return _Leaf(op, spec, listed)
        node = _object(raw, at, {"op", "fact", "value"})
        spec = spec_of(node["fact"])
        if op in _ORDERED and spec.type != FactType.INTEGER:
            raise InvalidRubricError(f"{spec.label} has no order to compare by.", at)
        return _Leaf(op, spec, (_value(spec, node["value"], at),))


# --- Scorers --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _BandTable:
    """Each band runs from its start up to the next one, so no value falls between two bands."""

    starts: tuple[int, ...]
    points: tuple[int, ...]

    def score(self, value: FactValue) -> int:
        reached = [points for start, points in zip(self.starts, self.points, strict=True) if start <= int(value)]
        return reached[-1]


@dataclass(frozen=True, slots=True)
class _Line:
    xs: tuple[int, ...]
    points: tuple[int, ...]

    def score(self, value: FactValue) -> int:
        x = int(value)
        if x <= self.xs[0]:
            return self.points[0]
        for index in range(1, len(self.xs)):
            if x <= self.xs[index]:
                start, end = self.points[index - 1], self.points[index]
                gone, span = x - self.xs[index - 1], self.xs[index] - self.xs[index - 1]
                # Rounds towards the start of the segment, whichever way it slopes.
                step = abs(end - start) * gone // span
                return start + step if end >= start else start - step
        return self.points[-1]


@dataclass(frozen=True, slots=True)
class _Choices:
    points: Mapping[FactValue, int]
    otherwise: int

    def score(self, value: FactValue) -> int:
        return self.points.get(value, self.otherwise)


type _Scorer = _BandTable | _Line | _Choices


def _read_steps(raw: object, spec: FactSpec, at: str, name: str, least: int) -> tuple[tuple[int, ...], tuple[int, ...]]:
    steps = [_object(step, at, {name, "points_bps"}) for step in _list(raw, at, least, MAX_STEPS)]
    starts = tuple(_whole(step[name], at, spec.minimum, spec.maximum) for step in steps)
    if list(starts) != sorted(set(starts)):
        raise InvalidRubricError("List the steps from the smallest value to the largest, each once.", at)
    return starts, tuple(_points(step["points_bps"], at) for step in steps)


def _read_scorer(raw: object, spec: FactSpec, at: str) -> _Scorer:
    kind = _member(ScorerKind, raw.get("kind") if isinstance(raw, Mapping) else None, at)
    fits = {
        ScorerKind.BAND_TABLE: FactType.INTEGER,
        ScorerKind.PIECEWISE_LINEAR_INT: FactType.INTEGER,
        ScorerKind.ENUM_POINTS: FactType.ENUM,
        ScorerKind.BOOLEAN_POINTS: FactType.BOOLEAN,
    }[kind]
    if spec.type != fits:
        raise InvalidRubricError(f"{spec.label} cannot be scored this way.", at)
    match kind:
        case ScorerKind.BAND_TABLE:
            starts, points = _read_steps(_object(raw, at, {"kind", "bands"})["bands"], spec, at, "from", 1)
            if starts[0] != spec.minimum:
                raise InvalidRubricError(f"The first band starts at {spec.minimum}.", at)
            return _BandTable(starts, points)
        case ScorerKind.PIECEWISE_LINEAR_INT:
            return _Line(*_read_steps(_object(raw, at, {"kind", "points"})["points"], spec, at, "x", 2))
        case ScorerKind.ENUM_POINTS:
            node = _object(raw, at, {"kind", "points", "otherwise_bps"})
            if not isinstance(node["points"], Mapping) or not node["points"]:
                raise InvalidRubricError("Give points for at least one value.", at)
            listed = {_value(spec, value, at): _points(points, at) for value, points in node["points"].items()}
            return _Choices(listed, _points(node["otherwise_bps"], at))
        case ScorerKind.BOOLEAN_POINTS:
            node = _object(raw, at, {"kind", "true_bps", "false_bps"})
            return _Choices({True: _points(node["true_bps"], at)}, _points(node["false_bps"], at))


# --- Parameters and the whole rubric --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Parameter:
    param_id: str
    label: str
    spec: FactSpec
    weight_bps: int
    missing_policy: MissingPolicy
    scorer: _Scorer


def _read_parameter(raw: object, at: str) -> Parameter:
    node = _object(
        raw, at, {"param_id", "label", "fact", "weight_bps", "missing_policy", "scorer"}, {"missing_justification"}
    )
    spec = spec_of(node["fact"])
    policy = _member(MissingPolicy, node["missing_policy"], at)
    if policy == MissingPolicy.PROPORTIONAL_RENORMALIZE and spec.source == FactSource.SELF_REPORTED:
        raise InvalidRubricError("Leaving a survey question blank would raise the score. Choose another way.", at)
    if policy == MissingPolicy.ZERO_POINTS:
        _text(node.get("missing_justification"), f"{at}.missing_justification", MIN_JUSTIFICATION, MAX_JUSTIFICATION)
    elif node.get("missing_justification", "") != "":
        raise InvalidRubricError("Only a parameter that gives no points for a missing fact needs a justification.", at)
    return Parameter(
        param_id=_name(node["param_id"], at),
        label=_text(node["label"], at, 1, MAX_LABEL),
        spec=spec,
        weight_bps=_whole(node["weight_bps"], at, 1, FULL_BPS),
        missing_policy=policy,
        scorer=_read_scorer(node["scorer"], spec, f"{at}.scorer"),
    )


@dataclass(frozen=True, slots=True)
class ParameterScore:
    param_id: str
    points_bps: int
    # What the parameter weighed for this applicant, after the weights of missing ones were shared out.
    weight_bps: int
    missing_policy_applied: MissingPolicy | None
    reason_code: ScoreReason

    def as_json(self) -> dict[str, Any]:
        return {
            "param_id": self.param_id,
            "points_bps": self.points_bps,
            "weight_bps": self.weight_bps,
            "missing_policy_applied": self.missing_policy_applied,
            "reason_code": self.reason_code,
        }


@dataclass(frozen=True, slots=True)
class Evaluation:
    outcome: GateOutcome
    reason_codes: tuple[str, ...]
    total_score_bps: int
    verified_parameter_count: int
    parameters: tuple[ParameterScore, ...]


def share_out(weights: Mapping[str, int]) -> dict[str, int]:
    """Scale positive ``weights`` so they make exactly 10,000, giving the points lost to rounding one each to the
    largest remainders. Equal remainders go to the smaller id first."""
    whole = sum(weights.values())
    if whole <= 0:
        return {}
    shares = {name: weight * FULL_BPS // whole for name, weight in weights.items()}
    left = FULL_BPS - sum(shares.values())
    by_remainder = sorted(weights, key=lambda name: (-(weights[name] * FULL_BPS % whole), name))
    for name in by_remainder[:left]:
        shares[name] += 1
    return shares


@dataclass(frozen=True, slots=True)
class Rubric:
    gate: _Branch | _Leaf
    parameters: tuple[Parameter, ...]

    @classmethod
    def read(cls, gates: object, parameters: object) -> Rubric:
        read = tuple(
            _read_parameter(raw, f"parameters[{index}]")
            for index, raw in enumerate(_list(parameters, "parameters", 1, MAX_PARAMETERS))
        )
        for index, one in enumerate(read):
            if one.param_id in {earlier.param_id for earlier in read[:index]}:
                raise InvalidRubricError("Use each parameter id once.", f"parameters[{index}]")
        if sum(one.weight_bps for one in read) != FULL_BPS:
            raise InvalidRubricError(f"The weights must add up to exactly {FULL_BPS} basis points.", "parameters")
        return cls(_GateReader().read(gates, "gates"), read)

    def _weights(self, facts: Facts) -> dict[str, int]:
        kept = {
            one.param_id: one.weight_bps
            for one in self.parameters
            if one.spec.key in facts or one.missing_policy != MissingPolicy.PROPORTIONAL_RENORMALIZE
        }
        return share_out(kept)

    def evaluate(self, facts: Facts) -> Evaluation:
        weights = self._weights(facts)
        scores = tuple(self._score(one, facts.get(one.spec.key), weights) for one in self.parameters)
        verdict = self.gate.judge(facts)
        codes = [] if verdict.holds else list(verdict.because)
        unknown = [
            f"{one.spec.key}:{GateReason.MISSING}"
            for one in self.parameters
            if one.spec.key not in facts and (one.missing_policy == MissingPolicy.REQUIRE_VERIFICATION or not weights)
        ]
        if verdict.holds is False:
            outcome = GateOutcome.INELIGIBLE
        elif verdict.holds is None or unknown:
            outcome = GateOutcome.NEEDS_VERIFICATION
            codes += unknown
        else:
            outcome = GateOutcome.ELIGIBLE
        return Evaluation(
            outcome=outcome,
            reason_codes=tuple(sorted(set(codes))),
            total_score_bps=sum(score.points_bps * score.weight_bps for score in scores) // FULL_BPS,
            verified_parameter_count=sum(
                one.spec.key in facts and facts[one.spec.key].is_verified for one in self.parameters
            ),
            parameters=scores,
        )

    @staticmethod
    def _score(one: Parameter, fact: Fact | None, weights: Mapping[str, int]) -> ParameterScore:
        weight = weights.get(one.param_id, 0)
        if fact is None:
            return ParameterScore(one.param_id, 0, weight, one.missing_policy, ScoreReason.MISSING)
        return ParameterScore(one.param_id, one.scorer.score(fact.value), weight, None, ScoreReason.SCORED)

    def category_weights(self) -> dict[str, int]:
        """How much each kind of fact counts, which is all an applicant is told about the scoring."""
        totals: dict[str, int] = {}
        for one in self.parameters:
            totals[one.spec.category.value] = totals.get(one.spec.category.value, 0) + one.weight_bps
        return dict(sorted(totals.items()))


def categories_of(reason_codes: Iterable[str]) -> list[str]:
    """What an applicant is told in place of a reason code, which would name the rule."""
    return sorted({spec_of(code.partition(":")[0]).category.value for code in reason_codes})


# --- Ranking --------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Standing:
    application_id: uuid.UUID
    total_score_bps: int
    verified_parameter_count: int
    submitted_at: datetime


def in_rank_order(standings: Iterable[Standing]) -> list[Standing]:
    return sorted(
        standings,
        key=lambda one: (
            -one.total_score_bps,
            -one.verified_parameter_count,
            one.submitted_at,
            one.application_id,
        ),
    )
