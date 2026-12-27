"""Applies the rules in force to an application and keeps what came of it.

An evaluation is never changed, only followed by another. Whoever calls this holds the application and a share of its
cycle, or the cycle alone, so no two evaluations of one application are made at once and the rules stay as they are.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.retention.services.subject_keys import SubjectTextSealer
from apps.scholarships.adapters.fact_sources import FactSubject, resolve_facts
from apps.scholarships.domain.enums import ApplicationState
from apps.scholarships.domain.facts import Fact, Facts
from apps.scholarships.domain.rubric import TIE_BREAKERS, Evaluation, Rubric
from apps.scholarships.domain.rules import UNDECIDED, WITH_STAFF
from apps.scholarships.models import (
    ApplicationFactSnapshot,
    EligibilityEvaluation,
    RubricVersion,
    ScholarshipApplication,
)
from apps.scholarships.services.case_text import read_codes, seal_codes
from apps.scholarships.services.context import Caller, LockedCase

NONCE_BYTES = 32
# Enough for every fact, and for the most criteria a cycle may have.
FACTS_ROOM = 4096
DETAILS_ROOM = 6144
_sealer = SubjectTextSealer()


def canonical(value: object) -> bytes:
    """One spelling for one meaning, so equal rules and equal facts have equal digests."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def rules_digest(gates: Mapping[str, Any], parameters: Sequence[Mapping[str, Any]]) -> str:
    rules = {"gates": gates, "parameters": parameters, "tie_breakers": TIE_BREAKERS}
    return hashlib.sha256(canonical(rules)).hexdigest()


def _written(facts: Facts) -> dict[str, Any]:
    return {key: {"value": fact.value, "verified": fact.is_verified} for key, fact in facts.items()}


def salted_digest(nonce: bytes, value: object) -> str:
    """Proves later what was read, and says nothing about it to anyone without the secret number."""
    return hashlib.sha256(nonce + canonical(value)).hexdigest()


def commitment(nonce: bytes, facts: Facts) -> str:
    return salted_digest(nonce, _written(facts))


def _keep_facts(
    app: ScholarshipApplication, rubric: RubricVersion, facts: Facts, now: datetime
) -> ApplicationFactSnapshot:
    nonce = secrets.token_bytes(NONCE_BYTES)
    kept = {"facts": _written(facts), "hash_nonce": nonce.hex()}
    return ApplicationFactSnapshot.objects.create(
        application=app,
        revision=app.current_revision,
        rubric_version=rubric,
        sealed_inputs_token=seal_codes(app.beneficiary_id, kept, room=FACTS_ROOM),
        inputs_commitment_sha256=commitment(nonce, facts),
        created_at=now,
    )


def read_facts(snapshot: ApplicationFactSnapshot, text: str | None) -> Facts | None:
    """The facts in an opened snapshot, or None once the person was erased."""
    if text is None:
        return None
    kept = json.loads(text)
    facts = {key: Fact(item["value"], item["verified"]) for key, item in kept["facts"].items()}
    if commitment(bytes.fromhex(kept["hash_nonce"]), facts) != snapshot.inputs_commitment_sha256:
        raise RuntimeError(f"Fact snapshot {snapshot.pk} does not match its digest.")
    return facts


@dataclass(frozen=True, slots=True)
class ResultDetails:
    """Why the rules gave an application its outcome, and the points for each criterion."""

    reasons: list[str]
    scores: list[dict[str, Any]]


def read_details(revealed: EligibilityEvaluation) -> ResultDetails | None:
    """From a row that ``reveal`` opened. None once the person was erased."""
    kept = read_codes(revealed.sealed_details)
    return None if kept is None else ResultDetails(kept["reasons"], kept["scores"])


def _record(
    app: ScholarshipApplication,
    version: RubricVersion,
    facts: Facts,
    result: Evaluation,
    last: EligibilityEvaluation | None,
    now: datetime,
) -> EligibilityEvaluation:
    return EligibilityEvaluation.objects.create(
        application=app,
        revision=app.current_revision,
        rubric_version=version,
        fact_snapshot=_keep_facts(app, version, facts, now),
        evaluation_sequence=last.evaluation_sequence + 1 if last else 1,
        gate_outcome=result.outcome.value,
        total_score_bps=result.total_score_bps,
        verified_parameter_count=result.verified_parameter_count,
        sealed_details=seal_codes(
            app.beneficiary_id,
            {"reasons": list(result.reason_codes), "scores": [score.as_json() for score in result.parameters]},
            room=DETAILS_ROOM,
        ),
        submitted_at=last.submitted_at if last else now,
        evaluated_at=now,
    )


def latest_evaluation(application_id: uuid.UUID) -> EligibilityEvaluation | None:
    """Needs system rights, and the caller decides what of it to show."""
    return (
        EligibilityEvaluation.objects.filter(application=application_id)
        .select_related("rubric_version")
        .order_by("-evaluation_sequence")
        .first()
    )


def evaluate_application(caller: Caller, app: ScholarshipApplication, rubric_id: uuid.UUID) -> EligibilityEvaluation:
    """Look the facts up afresh and apply the rules in force."""
    with caller.elevated():
        version = RubricVersion.objects.get(pk=rubric_id)
        subject = FactSubject(app.beneficiary_id, app.pk)
        facts = resolve_facts([subject])[subject]
        return _record(app, version, facts, version.rubric.evaluate(facts), latest_evaluation(app.pk), caller.now)


def evaluate_case(case: LockedCase, *, on_request: bool = False) -> EligibilityEvaluation | None:
    """After a step that may have changed the facts of a case that is with staff. A cycle that opened before cycles
    had rules scores nobody.

    ``on_request`` answers an applicant, who may have been sent the case back for information meanwhile."""
    app, rubric_id = case.application, case.cycle.active_rubric_version_id
    if rubric_id is None or ApplicationState(app.state) not in (UNDECIDED if on_request else WITH_STAFF):
        return None
    return evaluate_application(case.caller, app, rubric_id)


@dataclass(frozen=True, slots=True)
class Rescored:
    application: ScholarshipApplication
    before: EligibilityEvaluation
    facts: Facts
    after: Evaluation


def rescore(cycle_id: uuid.UUID, rubric: Rubric) -> Iterator[Rescored]:
    """What other rules make of every application sent to a cycle, from the facts each was last judged on. Using those
    and not today's keeps a change of rules from also being a change of facts. Someone erased is left out: their facts
    can no longer be read. Needs system rights."""
    applications = ScholarshipApplication.objects.filter(cycle=cycle_id, archived_at__isnull=True).exclude(
        state__in=[ApplicationState.DRAFT.value, ApplicationState.WITHDRAWN.value]
    )
    last: dict[uuid.UUID, EligibilityEvaluation] = {}
    for row in (
        EligibilityEvaluation.objects.filter(application__in=applications)
        .select_related("fact_snapshot", "application")
        .order_by("application_id", "evaluation_sequence")
    ):
        last[row.application_id] = row
    rows = list(last.values())
    texts = _sealer.unseal_each(
        SUBJECT_KIND, [(row.application.beneficiary_id, row.fact_snapshot.sealed_inputs_token) for row in rows]
    )
    for row, text in zip(rows, texts, strict=True):
        facts = read_facts(row.fact_snapshot, text)
        if facts is not None:
            yield Rescored(row.application, row, facts, rubric.evaluate(facts))


def reevaluate_cycle(cycle_id: uuid.UUID, version: RubricVersion, now: datetime) -> int:
    """Judge every application again by new rules, beside the results the old ones gave. Needs system rights."""
    made = 0
    for item in rescore(cycle_id, version.rubric):
        _record(item.application, version, item.facts, item.after, item.before, now)
        made += 1
    return made
