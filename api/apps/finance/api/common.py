"""What every finance view shares."""

from __future__ import annotations

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.finance.api import presenters as show
from apps.finance.models import FundPoolWithdrawal, MissionAllocation
from apps.finance.selectors import pages
from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import RateLimit

TAG = "finance"
BUDGET_TAG = "committee-budgets"
WRITES = RateLimit("finance:write", attempts=120, window_seconds=60)


def withdrawal_answer(request: HttpRequest, row: FundPoolWithdrawal, status: int = 200) -> JsonResponse:
    view = pages.describe_withdrawal(current_user(request), row, now=timezone.now())
    return show.withdrawal_response(view, status)


def allocation_answer(request: HttpRequest, row: MissionAllocation, status: int = 200) -> JsonResponse:
    view = pages.describe_allocation(current_user(request), row, now=timezone.now())
    return show.allocation_response(view, status)
