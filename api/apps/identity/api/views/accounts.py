"""Finding the account of the person a role is given to."""

from __future__ import annotations

from django.http import HttpRequest, JsonResponse

from apps.identity.api import schemas as s
from apps.identity.api.decorators import current_user, rate_limited, require_authenticated, require_policy
from apps.identity.api.routing import EndpointSpec, endpoint, parse_query, respond
from apps.identity.api.views.common import HOUR, requester_key
from apps.identity.domain.policy import Action
from apps.identity.services import account_names

SEARCHES_PER_HOUR = 60


@endpoint(
    EndpointSpec(
        "findAccounts",
        "Accounts whose name contains the text, or whose address begins with it. Every search is recorded.",
        "grants",
        s.AccountListResponse,
        query=s.AccountQuery,
        errors=(429,),
    )
)
@require_authenticated
@require_policy(Action.ACCESS_GRANT)
@rate_limited("account-search", SEARCHES_PER_HOUR, HOUR, requester_key)
def find_accounts(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.AccountQuery)
    found = account_names.find_accounts(current_user(request), query.search)
    return respond(
        s.AccountListResponse(
            items=[s.FoundAccount(id=one.user_id, name=one.name, email=one.email, is_open=one.is_open) for one in found]
        )
    )
