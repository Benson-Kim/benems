"""Scholarship numbers that a survey's text can name."""

from __future__ import annotations

from datetime import datetime

from django.db.models import Q

from apps.beneficiaries.models import Beneficiary
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.scholarships.domain import rules
from apps.scholarships.models import ScholarshipAward
from apps.surveys.domain.figures import Figure


def _awarded_students(now: datetime) -> int:
    """Each person once, however many records of them were merged."""
    today = rules.programme_date(now)
    running = ScholarshipAward.objects.filter(ScholarshipAward.running(today)).values("application__beneficiary")
    with rls_transaction(SYSTEM_CONTEXT):
        return Beneficiary.objects.filter(
            Q(pk__in=running, merged_into__isnull=True)
            | Q(pk__in=Beneficiary.objects.filter(pk__in=running).values("merged_into"))
        ).count()


AWARDED_STUDENTS = Figure("awarded_students", "Graduates with a running scholarship", _awarded_students)
