"""Scholarship numbers that a survey's text can name."""

from __future__ import annotations

from datetime import datetime

from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.adapters.graduate_directory import graduate_directory
from apps.scholarships.domain import rules
from apps.scholarships.models import ScholarshipAward
from apps.surveys.domain.figures import Figure


def _awarded_students(now: datetime) -> int:
    running = ScholarshipAward.running(rules.programme_date(now))
    with rls_transaction(SYSTEM_CONTEXT):
        holders = set(ScholarshipAward.objects.filter(running).values_list("application__beneficiary_id", flat=True))
    return graduate_directory().count_people(holders)


AWARDED_STUDENTS = Figure("awarded_students", "Graduates with a running scholarship", _awarded_students)
