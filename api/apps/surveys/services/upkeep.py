"""Survey records whose time has ended."""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db.models import QuerySet
from django.utils import timezone

from apps.surveys.domain.limits import ANONYMOUS_RESPONSE_DAYS
from apps.surveys.models import SurveyAnonymousResponse, SurveyDraft


def expired_drafts(now: datetime) -> QuerySet[SurveyDraft]:
    return SurveyDraft.objects.filter(expires_on__lt=timezone.localdate(now))


def expired_anonymous_responses(now: datetime) -> QuerySet[SurveyAnonymousResponse]:
    """A day later than the time they are kept, which the database counts from midnight in its own time zone."""
    last = timezone.localdate(now) - timedelta(days=ANONYMOUS_RESPONSE_DAYS + 1)
    return SurveyAnonymousResponse.objects.filter(bucket_date__lte=last)
