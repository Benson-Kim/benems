"""Team profiles, for reading and for choosing people."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.services.acting import coverage_for
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.teams.models import TeamMember

MEMBERS = Keyset("team-members", ("name", "id"))


def is_current(now: datetime) -> Q:
    today = timezone.localdate(now)
    return Q(archived_at__isnull=True) & (Q(active_until__isnull=True) | Q(active_until__gte=today))


def current_members(ids: Iterable[uuid.UUID], now: datetime) -> dict[uuid.UUID, TeamMember]:
    """The people among ``ids`` who can be given work; refuses the rest."""
    wanted = set(ids)
    found = {member.pk: member for member in TeamMember.objects.filter(is_current(now), pk__in=wanted)}
    if len(found) != len(wanted):
        raise ValidationError("Choose current team members.")
    return found


def _visible(user: AppUser, now: datetime) -> QuerySet[TeamMember]:
    """Whoever manages one event picks from the current team; who left, and why, is for the organization."""
    everything = coverage_for(user, Action.TEAM_MANAGE, now).everything
    return TeamMember.objects.all() if everything else TeamMember.objects.filter(archived_at__isnull=True)


def list_members(
    user: AppUser, *, cursor: str | None, limit: int, archived: bool = False, now: datetime | None = None
) -> CursorPage[TeamMember]:
    now = now or timezone.now()
    if archived:
        authorize(user, Action.TEAM_MANAGE, AuthorizationContext(now=now))
    members = _visible(user, now).filter(archived_at__isnull=not archived)
    return cursor_page(members, MEMBERS, cursor=cursor, limit=limit)


def get_member(user: AppUser, member_id: uuid.UUID, now: datetime | None = None) -> TeamMember:
    member = _visible(user, now or timezone.now()).filter(pk=member_id).first()
    if member is None:
        raise NotFoundError()
    return member
