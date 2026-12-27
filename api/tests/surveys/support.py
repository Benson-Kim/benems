"""Builders for surveys and the people who send and answer them. Every name is invented."""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from django.db.models import Model
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.identity.domain.roles import Role
from apps.identity.models import AppUser
from apps.platform.http.etag import IfMatch, etag_for
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.models import School
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.enums import CampaignMode
from apps.surveys.models import SurveyAssignment, SurveyCampaign, SurveyInstrumentVersion
from apps.surveys.services import campaigns, instruments, portal
from apps.surveys.services.context import Scope
from apps.surveys.services.definitions import DEFINITION
from tests.people import new_graduate, new_school, staff

_numbers = itertools.count(1)


def at(version: int) -> IfMatch:
    return IfMatch(frozenset({etag_for(version)}))


def fresh[M: Model](row: M) -> M:
    with rls_transaction(SYSTEM_CONTEXT):
        return type(row)._default_manager.get(pk=row.pk)


def rows[M: Model](model: type[M], **where: Any) -> list[M]:
    with rls_transaction(SYSTEM_CONTEXT):
        return list(model._default_manager.filter(**where))


def options(*ids: str) -> list[dict[str, str]]:
    return [{"id": one, "label": one.replace("_", " ").capitalize()} for one in ids]


def choice(question_id: str, *ids: str, **extra: Any) -> dict[str, Any]:
    return {
        "kind": "single_select",
        "id": question_id,
        "label": f"Which {question_id}?",
        "options": options(*(ids or ("yes", "no"))),
        **extra,
    }


def words(question_id: str, **extra: Any) -> dict[str, Any]:
    return {"kind": "long_text", "id": question_id, "label": f"Tell us about {question_id}", "required": False, **extra}


def files(question_id: str, **extra: Any) -> dict[str, Any]:
    return {
        "kind": "evidence_reference",
        "id": question_id,
        "label": f"Add {question_id}",
        "required": False,
        "max_files": 2,
        **extra,
    }


def shown_when(question_id: str, other: str, value: str) -> dict[str, Any]:
    return {"question_id": question_id, "when": {"op": "eq", "question": other, "value": value}}


def definition(*questions: Mapping[str, Any], rules: list[dict[str, Any]] | None = None, title: str = "") -> Definition:
    return DEFINITION.validate_python(
        {"title": title or "How are you doing?", "questions": list(questions), "rules": rules or []}
    )


STUDYING = definition(
    choice("studying"),
    choice("course", "arts", "science"),
    words("comment"),
    rules=[shown_when("course", "studying", "yes")],
)
# The same without the question answered in people's own words, which an anonymous campaign cannot ask.
CHOICES_ONLY = definition(
    choice("studying"), choice("course", "arts", "science"), rules=[shown_when("course", "studying", "yes")]
)


@dataclass
class World:
    """One school, someone who runs its surveys for the whole organization, and graduates with accounts."""

    school: School
    coordinator: AppUser
    now: datetime
    graduates: list[tuple[AppUser, Beneficiary]] = field(default_factory=list)

    @property
    def today(self) -> date:
        return timezone.localdate(self.now)

    def people(self, count: int) -> list[tuple[AppUser, Beneficiary]]:
        while len(self.graduates) < count:
            self.graduates.append(new_graduate(self.school, f"Graduate {len(self.graduates) + 1} Example"))
        return self.graduates[:count]

    def template(self, content: Definition = STUDYING) -> instruments.Instrument:
        return instruments.create_instrument(
            self.coordinator, code=f"TST-{next(_numbers)}", scope=Scope(), definition=content, now=self.now
        )

    def published(self, content: Definition = STUDYING) -> SurveyInstrumentVersion:
        made = self.template(content)
        found = instruments.publish(self.coordinator, made.row.pk, expected=at(made.row.version), now=self.now)
        return fresh(found.versions[0])

    def campaign(self, content: Definition | None = None, **terms: Any) -> SurveyCampaign:
        fitting = CHOICES_ONLY if terms.get("mode") == CampaignMode.ANONYMOUS else STUDYING
        version = self.published(content or fitting)
        scope = terms.pop("scope", Scope())
        values = {
            "title": "Yearly check-in",
            "mode": CampaignMode.IDENTIFIED,
            "min_k_anonymity": 5,
            "closes_on": self.today + timedelta(days=14),
            **terms,
        }
        found = campaigns.create_campaign(
            self.coordinator,
            instrument_id=version.instrument_id,
            template_version=version.template_version,
            terms=campaigns.Terms(**values),
            scope=scope,
            now=self.now,
        )
        return found.row

    def opened(self, content: Definition | None = None, *, people: int = 1, **terms: Any) -> SurveyCampaign:
        ids = [person.pk for _, person in self.people(people)]
        row = self.campaign(content, **terms)
        chosen = None if row.is_anonymous else ids
        return campaigns.open_campaign(self.coordinator, row.pk, chosen, expected=at(row.version), now=self.now).row

    def anonymous(self, content: Definition | None = None, *, people: int = 6, **terms: Any) -> SurveyCampaign:
        return self.opened(content, people=people, mode=CampaignMode.ANONYMOUS, **terms)

    def closed(self, row: SurveyCampaign) -> SurveyCampaign:
        version = fresh(row).version
        return campaigns.close_campaign(self.coordinator, row.pk, expected=at(version), now=self.now).row

    def assignment(self, row: SurveyCampaign, index: int = 0) -> SurveyAssignment:
        return rows(SurveyAssignment, campaign=row, beneficiary=self.graduates[index][1])[0]

    def save(
        self, row: SurveyCampaign, answers: Mapping[str, object], index: int = 0, **extra: Any
    ) -> portal.OwnSurvey:
        mine = self.assignment(row, index)
        expected = at(extra.pop("version", mine.version))
        now = extra.pop("now", self.now)
        return portal.save_own_draft(self.graduates[index][0], mine.pk, answers, expected=expected, now=now)

    def send(
        self, row: SurveyCampaign, answers: Mapping[str, object], index: int = 0, **extra: Any
    ) -> portal.OwnSurvey:
        mine = self.assignment(row, index)
        expected = at(extra.pop("version", mine.version))
        now = extra.pop("now", self.now)
        return portal.submit_own_survey(self.graduates[index][0], mine.pk, answers, expected=expected, now=now)


def new_world() -> World:
    # A little ahead, so that every grant a test makes has already begun.
    return World(new_school(), staff(Role.LEADERSHIP_COORDINATOR), timezone.now() + timedelta(minutes=5))
