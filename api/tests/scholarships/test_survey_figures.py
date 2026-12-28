"""The scholarship numbers that surveys name."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.scholarships.adapters.survey_figures import AWARDED_STUDENTS
from apps.scholarships.domain.enums import AwardCommand
from apps.scholarships.models import ScholarshipAward
from apps.scholarships.services import awards, queries
from tests.scholarships.support import REASON, Graduate, Office, match, merge, new_graduate

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("decisions_open")]


def _started(office: Office, graduate: Graduate | None = None) -> ScholarshipAward:
    award = office.award(office.approved(graduate))
    return awards.transition_award(
        office.coordinator,
        award.pk,
        AwardCommand.ACTIVATE,
        reason=REASON,
        expected=match(award.version),
        now=timezone.now(),
    )


def test_running_scholarships_are_counted_from_their_first_day_to_their_last(office: Office) -> None:
    now = timezone.now()
    waiting = office.award(office.approved())
    assert waiting.starts_on
    assert waiting.ends_on
    assert AWARDED_STUDENTS.count(now) == 0
    _started(office, new_graduate())
    assert AWARDED_STUDENTS.count(now) == 1
    today = now.date()
    assert AWARDED_STUDENTS.count(now + (waiting.starts_on - today) - timedelta(days=2)) == 0
    assert AWARDED_STUDENTS.count(now + (waiting.ends_on - today) + timedelta(days=2)) == 0


def test_a_person_with_two_records_is_counted_once(office: Office) -> None:
    double, kept = new_graduate(), new_graduate()
    for graduate in (double, kept):
        _started(office, graduate)
    now = timezone.now()
    assert AWARDED_STUDENTS.count(now) == queries.summary(office.coordinator, now=now).active_holders == 2
    merge(double, kept)
    assert AWARDED_STUDENTS.count(now) == queries.summary(office.coordinator, now=now).active_holders == 1
