"""What every scholarship view shares."""

from __future__ import annotations

from django.http import HttpRequest

from apps.identity.api.decorators import current_user, rate_limited
from apps.identity.api.endpoints import RateLimit

TAG = "scholarships"
PORTAL_TAG = "scholarship-portal"

MINUTE = 60
HOUR = 3600

STAFF_WRITES = RateLimit("scholarships:staff-write", 120, MINUTE)
PORTAL_WRITES = RateLimit("scholarships:portal-write", 60, HOUR)


def _sender(request: HttpRequest) -> str:
    return str(current_user(request).pk)


staff_searches = rate_limited("scholarships:staff-search", 240, MINUTE, _sender)
# Trying rules over and over would tell single people apart.
rule_trials = rate_limited("scholarships:rule-trial", 30, HOUR, _sender)
portal_reads = rate_limited("scholarships:portal-read", 240, MINUTE, _sender)
