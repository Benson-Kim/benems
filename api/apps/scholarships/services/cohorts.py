"""What rules would do to a group of people, told only in counts.

Within one answer, no count stands for fewer than five people and none can be worked out from the others: a count that
would allow it is left out.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError
from apps.publications.domain.disclosure import withheld
from apps.scholarships.adapters.fact_sources import FactSubject, resolve_facts
from apps.scholarships.domain.enums import ApplicationState, ScoreVisibility
from apps.scholarships.domain.errors import InvalidTransitionError
from apps.scholarships.domain.facts import Facts
from apps.scholarships.domain.rubric import FULL_BPS, Evaluation, GateOutcome
from apps.scholarships.models import ScholarshipApplication, ScholarshipCycle
from apps.scholarships.services.context import CYCLE, Caller, finish, reviews_owed, writing
from apps.scholarships.services.evaluations import Rescored
from apps.scholarships.services.rubrics import Rules, refuse_cycle_conflict

SMALLEST_GROUP = 5
SCORE_BUCKETS = 5
MAX_COHORT = 5000


class Cohort(StrEnum):
    APPLICANTS = "APPLICANTS"
    # Nobody has applied yet, so the rules are tried on every graduate on record instead.
    GRADUATES = "GRADUATES"


class SchoolBand(StrEnum):
    NATIONAL = "NATIONAL"
    COUNTY = "COUNTY"
    SUB_COUNTY = "SUB_COUNTY"
    OTHER = "OTHER"


_BANDS = {
    "National": SchoolBand.NATIONAL,
    "Extra-County": SchoolBand.COUNTY,
    "County": SchoolBand.COUNTY,
    "Sub-County": SchoolBand.SUB_COUNTY,
}

type _Groups = dict[str, set[str]]


def told(groups: Mapping[str, Collection[str]]) -> dict[str, int | None]:
    """How many people are in each group, or None where saying so would tell about a few of them."""
    names = list(groups)
    left_out = withheld([], [groups[name] for name in names], SMALLEST_GROUP)
    return {name: None if index in left_out else len(groups[name]) for index, name in enumerate(names)}


def changes_told(changes: Sequence[Rescored]) -> dict[str, int | None]:
    """How an amendment would move the results of a cycle."""
    groups: _Groups = {
        name: set() for name in ("evaluated", "newly_eligible", "no_longer_eligible", "score_raised", "score_lowered")
    }
    for item in changes:
        who, before, after = str(item.application.pk), item.before, item.after
        was_eligible = before.gate_outcome == GateOutcome.ELIGIBLE.value
        is_eligible = after.outcome == GateOutcome.ELIGIBLE
        belongs = {
            "evaluated": True,
            "newly_eligible": is_eligible and not was_eligible,
            "no_longer_eligible": was_eligible and not is_eligible,
            "score_raised": after.total_score_bps > before.total_score_bps,
            "score_lowered": after.total_score_bps < before.total_score_bps,
        }
        for name, is_in in belongs.items():
            if is_in:
                groups[name].add(who)
    return told(groups)


@dataclass(frozen=True, slots=True)
class BandFigures:
    band: SchoolBand
    people: int | None
    outcomes: dict[GateOutcome, int | None]
    # From the lowest fifth of the scale to the highest.
    scores: list[int | None]


@dataclass(frozen=True, slots=True)
class Preview:
    cohort: Cohort
    people: int | None
    bands: list[BandFigures]
    # The cohort is larger than one preview reads.
    is_partial: bool


def _band(facts: Facts) -> SchoolBand:
    school = facts.get("school.school_type")
    return _BANDS.get(str(school.value), SchoolBand.OTHER) if school else SchoolBand.OTHER


def _bucket(result: Evaluation) -> int:
    return min(result.total_score_bps * SCORE_BUCKETS // FULL_BPS, SCORE_BUCKETS - 1)


def _figures(judged: Sequence[tuple[Facts, Evaluation]]) -> tuple[int | None, list[BandFigures]]:
    groups: _Groups = {"all": set()}
    for band in SchoolBand:
        groups[band] = set()
        groups.update({f"{band}:{outcome}": set() for outcome in GateOutcome})
        groups.update({f"{band}:{bucket}": set() for bucket in range(SCORE_BUCKETS)})
    for index, (facts, result) in enumerate(judged):
        band = _band(facts)
        for name in ("all", band, f"{band}:{result.outcome}", f"{band}:{_bucket(result)}"):
            groups[name].add(str(index))
    counts = told(groups)
    return counts["all"], [
        BandFigures(
            band,
            counts[band],
            {outcome: counts[f"{band}:{outcome}"] for outcome in GateOutcome},
            [counts[f"{band}:{bucket}"] for bucket in range(SCORE_BUCKETS)],
        )
        for band in SchoolBand
    ]


def _cohort(caller: Caller, cycle_id: uuid.UUID) -> tuple[Cohort, list[FactSubject], bool]:
    with caller.elevated():
        applied = (
            ScholarshipApplication.objects.filter(cycle=cycle_id, archived_at__isnull=True)
            .exclude(state__in=[ApplicationState.DRAFT.value, ApplicationState.WITHDRAWN.value])
            .order_by("pk")
        )
        subjects = [
            FactSubject(graduate_id, application_id)
            for application_id, graduate_id in applied.values_list("pk", "beneficiary_id")[: MAX_COHORT + 1]
        ]
        if subjects:
            return Cohort.APPLICANTS, subjects[:MAX_COHORT], len(subjects) > MAX_COHORT
        graduates = Beneficiary.objects.filter(archived_at__isnull=True, merged_into__isnull=True).order_by("pk")
        subjects = [FactSubject(pk) for pk in graduates.values_list("pk", flat=True)[: MAX_COHORT + 1]]
        return Cohort.GRADUATES, subjects[:MAX_COHORT], len(subjects) > MAX_COHORT


def refuse_pending_reviewer(caller: Caller, cycle: ScholarshipCycle) -> None:
    """Trying rule after rule would tell a reviewer about the facts behind a score they may not read yet."""
    is_closed = cycle.score_visibility_policy != ScoreVisibility.VISIBLE_TO_ASSIGNED_REVIEWERS.value
    if is_closed and reviews_owed(caller, cycle.pk):
        raise InvalidTransitionError("Record the recommendations you owe in this cycle before trying rules out.")


def preview_rules(user: AppUser, cycle_id: uuid.UUID, written: Rules, *, now: datetime) -> Preview:
    """Try rules out without storing them. Someone with a tie to an applicant is refused: trying rule after rule
    would tell them how that person stands."""
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SCHOLARSHIP_MANAGE)
        cycle = ScholarshipCycle.objects.filter(pk=cycle_id).first()
        if cycle is None:
            raise NotFoundError("Scholarship cycle not found.")
        refuse_cycle_conflict(cycle_id)
        refuse_pending_reviewer(caller, cycle)
        cohort, subjects, is_partial = _cohort(caller, cycle_id)
        rubric = written.rubric
        people, bands = _figures([(facts, rubric.evaluate(facts)) for facts in resolve_facts(subjects).values()])
        finish(
            caller,
            decision,
            "scholarship.rubric.preview",
            CYCLE,
            cycle_id,
            {"cohort": cohort.value, "rules_sha256": written.digest},
        )
        return Preview(cohort, people, bands, is_partial)
