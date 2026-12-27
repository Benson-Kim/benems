"""Every fact a scholarship rule may ask about. A key that is not listed here cannot appear in a rule, an attestation or
a snapshot, and the database holds the same list.

Nothing that came from a safeguarding concern belongs here: no welfare, abuse, vulnerability or protection flag, and no
figure worked out from one. Such a fact would let a score reveal the concern to everyone who may read scores.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from apps.platform.domain.errors import ValidationError

MAX_CODED_LENGTH = 32
FORBIDDEN_THEMES = ("safeguard", "welfare", "abuse", "vulnerab", "protection", "neglect", "harm", "risk")

type FactValue = bool | int | str


class FactSource(StrEnum):
    VERIFIED = "VERIFIED"
    # What an applicant said in a survey, from a question its author marked as safe to use for eligibility. It counts
    # once a member of staff vouches that this answer, in this survey, is the one the rules mean.
    SELF_REPORTED = "SELF_REPORTED"


class FactType(StrEnum):
    ENUM = "enum"
    INTEGER = "integer"
    BOOLEAN = "boolean"


class FactCategory(StrEnum):
    """How a fact is named to an applicant, who is never told the rule or the value behind it."""

    STUDY_STAGE = "STUDY_STAGE"
    RECORD_STATUS = "RECORD_STATUS"
    AGE = "AGE"
    LOCATION = "LOCATION"
    SCHOOL = "SCHOOL"
    ACADEMIC_RESULTS = "ACADEMIC_RESULTS"
    ATTENDANCE = "ATTENDANCE"
    EARLIER_AWARDS = "EARLIER_AWARDS"
    DOCUMENTS = "DOCUMENTS"
    FINANCIAL_NEED = "FINANCIAL_NEED"
    ADMISSION = "ADMISSION"
    COMMUNITY_SERVICE = "COMMUNITY_SERVICE"
    HOUSEHOLD = "HOUSEHOLD"
    STUDY_PLAN = "STUDY_PLAN"


@dataclass(frozen=True, slots=True)
class FactSpec:
    key: str
    label: str
    type: FactType
    category: FactCategory
    source: FactSource = FactSource.VERIFIED
    allowed: tuple[str, ...] = ()
    minimum: int = 0
    maximum: int = 0
    # Whether staff attest it, because no record settles it.
    is_attestable: bool = False

    def accepts(self, value: object) -> bool:
        match self.type:
            case FactType.BOOLEAN:
                return isinstance(value, bool)
            case FactType.INTEGER:
                return isinstance(value, int) and not isinstance(value, bool) and self.minimum <= value <= self.maximum
            case FactType.ENUM:
                return isinstance(value, str) and value in self.allowed

    @property
    def survey_question_id(self) -> str:
        """The question whose answer this is, in whichever survey asks it."""
        if self.source != FactSource.SELF_REPORTED:
            raise ValueError(f"{self.key} does not come from a survey.")
        return self.key.removeprefix(SURVEY_PREFIX)


@dataclass(frozen=True, slots=True)
class Fact:
    """A known value. A fact nobody knows has no entry at all."""

    value: FactValue
    is_verified: bool = True


type Facts = Mapping[str, Fact]

ATTESTATION_PREFIX = "attestation."
SURVEY_PREFIX = "survey."
COUNTY_CODES = tuple(f"{number:03d}" for number in range(1, 48))
NEED_BANDS = ("none", "partial", "full")

_T, _C = FactType, FactCategory
_SPECS = (
    FactSpec(
        "beneficiary.stage",
        "Study stage",
        _T.ENUM,
        _C.STUDY_STAGE,
        allowed=("Secondary student", "College student", "Graduate"),
    ),
    FactSpec(
        "beneficiary.status",
        "Record status",
        _T.ENUM,
        _C.RECORD_STATUS,
        allowed=(
            "Active",
            "On Hold",
            "Needs Follow-up",
            "Graduated Secondary",
            "Awaiting Placement",
            "Transferred",
            "Inactive",
        ),
    ),
    FactSpec("beneficiary.is_minor", "Under eighteen", _T.BOOLEAN, _C.AGE),
    FactSpec("beneficiary.county_code", "Home county", _T.ENUM, _C.LOCATION, allowed=COUNTY_CODES),
    FactSpec(
        "school.school_type",
        "School type",
        _T.ENUM,
        _C.SCHOOL,
        allowed=("National", "Extra-County", "County", "Sub-County", "College"),
    ),
    FactSpec(
        "education.latest_term_mean_points_x100",
        "Latest term mean points, times 100",
        _T.INTEGER,
        _C.ACADEMIC_RESULTS,
        maximum=1200,
    ),
    FactSpec(
        "education.attendance_pct_x100",
        "Attendance percentage, times 100",
        _T.INTEGER,
        _C.ATTENDANCE,
        maximum=10_000,
        is_attestable=True,
    ),
    FactSpec("scholarships.prior_award_count", "Earlier awards", _T.INTEGER, _C.EARLIER_AWARDS, maximum=99),
    FactSpec("scholarships.active_award_exists", "Holds a running award", _T.BOOLEAN, _C.EARLIER_AWARDS),
    FactSpec("documents.required_count_verified", "Required documents verified", _T.INTEGER, _C.DOCUMENTS, maximum=20),
    FactSpec(
        "attestation.fee_need_band",
        "Fee need, attested",
        _T.ENUM,
        _C.FINANCIAL_NEED,
        allowed=NEED_BANDS,
        is_attestable=True,
    ),
    FactSpec(
        "attestation.household_income_band",
        "Household income band, attested",
        _T.ENUM,
        _C.FINANCIAL_NEED,
        allowed=("band_1", "band_2", "band_3", "band_4", "band_5"),
        is_attestable=True,
    ),
    FactSpec("attestation.admission_confirmed", "Admission confirmed", _T.BOOLEAN, _C.ADMISSION, is_attestable=True),
    FactSpec(
        "attestation.community_service_hours",
        "Community service hours, attested",
        _T.INTEGER,
        _C.COMMUNITY_SERVICE,
        maximum=5000,
        is_attestable=True,
    ),
    FactSpec(
        "survey.household_size",
        "Household size",
        _T.INTEGER,
        _C.HOUSEHOLD,
        FactSource.SELF_REPORTED,
        minimum=1,
        maximum=40,
        is_attestable=True,
    ),
    FactSpec(
        "survey.siblings_in_school",
        "Siblings in school",
        _T.INTEGER,
        _C.HOUSEHOLD,
        FactSource.SELF_REPORTED,
        maximum=20,
        is_attestable=True,
    ),
    FactSpec(
        "survey.fee_support",
        "Fee support already received",
        _T.ENUM,
        _C.FINANCIAL_NEED,
        FactSource.SELF_REPORTED,
        allowed=NEED_BANDS,
        is_attestable=True,
    ),
    FactSpec(
        "survey.study_mode",
        "Study mode",
        _T.ENUM,
        _C.STUDY_PLAN,
        FactSource.SELF_REPORTED,
        allowed=("full_time", "part_time"),
        is_attestable=True,
    ),
)
FACT_CATALOG: Mapping[str, FactSpec] = MappingProxyType({spec.key: spec for spec in _SPECS})


class UnknownFactError(ValidationError):
    code = "unknown_fact"
    default_message = "Rules may use only the facts in the catalog."


def spec_of(key: object) -> FactSpec:
    spec = FACT_CATALOG.get(key) if isinstance(key, str) else None
    if spec is None:
        raise UnknownFactError()
    return spec


def check_attested(key: str, value: object) -> FactSpec:
    spec = spec_of(key)
    if not spec.is_attestable:
        raise ValidationError("The server works this fact out from its own records, so nobody attests it.")
    if not spec.accepts(value):
        raise ValidationError(f"{spec.label}: this value is not one the catalog allows.")
    return spec


def known_facts(values: Mapping[str, Fact | None]) -> dict[str, Fact]:
    """The facts whose value the catalog accepts. Anything else counts as not known, and never as a guess."""
    return {key: fact for key, fact in values.items() if fact is not None and spec_of(key).accepts(fact.value)}
