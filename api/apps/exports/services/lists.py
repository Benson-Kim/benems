"""The exports a person asked for, and the ones waiting for their decision."""

from __future__ import annotations

from datetime import datetime

from cryptography.fernet import InvalidToken

from apps.exports.domain.datasets import Dataset, Sensitivity, all_datasets, dataset
from apps.exports.models import Export
from apps.exports.services.coverage import Coverage
from apps.exports.services.requests import scopes_of
from apps.identity.domain.policy import Action, has_role_for
from apps.identity.models import AppUser
from apps.identity.services.authorization import load_actor
from apps.identity.services.compartments import in_own_compartment
from apps.platform.domain.errors import ValidationError
from apps.platform.services.crypto import KeyRing, seal, unseal
from apps.platform.services.paging import INVALID_CURSOR, MAX_PAGE_SIZE, CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, actor_context_for_user, rls_transaction

NEWEST_FIRST = Keyset("exports", ("-created_at", "id"))
OLDEST_FIRST = Keyset("export-approvals", ("created_at", "id"))
# A page of decisions reads at most this many pages of waiting exports, so its cost has a ceiling.
_MAX_READS = 10


@in_own_compartment
def offered_datasets(actor: AppUser, now: datetime) -> list[Dataset]:
    """Datasets whose records this person may read somewhere."""
    facts = load_actor(actor)
    return [source for source in all_datasets() if has_role_for(facts, source.read_action, now)]


def list_own_exports(actor: AppUser, *, cursor: str | None, limit: int) -> CursorPage[Export]:
    ctx = actor_context_for_user(actor)
    if ctx is None:
        return CursorPage([], None)
    with rls_transaction(ctx):
        return cursor_page(Export.objects.filter(requested_by_id=actor.pk), NEWEST_FIRST, cursor=cursor, limit=limit)


class _Decider:
    def __init__(self, person: AppUser, now: datetime) -> None:
        self._person = person
        self._now = now
        self._coverage: dict[tuple[str, str], Coverage] = {}

    def may_decide(self, export: Export) -> bool:
        source = dataset(export.dataset)
        if source is None:
            return False
        key = (export.dataset, export.sensitivity)
        if key not in self._coverage:
            self._coverage[key] = Coverage(
                self._person, Action.EXPORT_APPROVE, source, Sensitivity(export.sensitivity), self._now
            )
        scopes = scopes_of(export)
        decisions = self._coverage[key].decide(scopes)
        return bool(scopes) and all(decisions[scope].allowed for scope in scopes)


def _opened(cursor: str) -> str:
    """This list's cursor can point at an export left out of it, so the reader gets it encrypted."""
    try:
        return unseal(cursor, KeyRing.MFA)
    except (InvalidToken, ValueError):
        raise ValidationError(INVALID_CURSOR) from None


@in_own_compartment
def list_waiting_exports(actor: AppUser, *, now: datetime, cursor: str | None, limit: int) -> CursorPage[Export]:
    """Exports this person could decide on right now, longest-waiting first. Others are left out entirely, so
    neither their number nor their purpose shows; a page can therefore hold fewer than ``limit``."""
    decider = _Decider(actor, now)
    found: list[Export] = []
    cursor = _opened(cursor) if cursor else None
    with rls_transaction(SYSTEM_CONTEXT):
        waiting = Export.objects.filter(status=Export.Status.AWAITING_APPROVAL, expires_at__gt=now).exclude(
            requested_by_id=actor.pk
        )
        for _ in range(_MAX_READS):
            size = min(limit - len(found), MAX_PAGE_SIZE)
            page = cursor_page(waiting, OLDEST_FIRST, cursor=cursor, limit=size)
            found += [export for export in page.items if decider.may_decide(export)]
            cursor = page.next_cursor
            if cursor is None or len(found) >= limit:
                break
    return CursorPage(found, seal(cursor, KeyRing.MFA) if cursor else None)
