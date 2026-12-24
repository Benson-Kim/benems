"""Changes to team profiles. Nothing here changes a sign-in account; linking one to a profile is an access decision,
because the person then sees and moves the tasks the profile is on."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import ManyToOneRel, ProtectedError, Q
from django.utils import timezone

from apps.identity.domain.policy import Action, AuthorizationContext
from apps.identity.models import AppUser
from apps.identity.services.authorization import authorize
from apps.platform.domain.errors import ConflictError, NotFoundError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.platform.records import apply_changes, is_duplicate
from apps.platform.services.acting import elevated, hold_accounts, record_success
from apps.platform.services.sensitive_reads import guard_sensitive_read
from apps.teams.models import TaskChange, TeamMember

ACCOUNT_TAKEN = "That account already has a team profile."
ACCOUNT_CLOSED = "Choose an account that can sign in."
STILL_NAMED = "This team member is named on other records, so the profile must stay."


@dataclass(frozen=True, slots=True)
class MemberDraft:
    name: str
    active_until: date | None = None


def _is_named(member: TeamMember) -> bool:
    """Whether any other record, of any app, or a task's history names this person."""
    for relation in TeamMember._meta.get_fields(include_hidden=True):
        if (
            isinstance(relation, ManyToOneRel)
            and relation.field.model._base_manager.filter(**{relation.field.name: member}).exists()
        ):
            return True
    named = str(member.pk)
    people = [TaskChange.Kind.CREATED.value, TaskChange.Kind.ASSIGNED.value]
    return TaskChange.objects.filter(Q(from_value=named) | Q(to_value=named), kind__in=people).exists()


def _held(user: AppUser, member_id: uuid.UUID, if_match: IfMatch) -> TeamMember:
    hold_accounts(user)
    member = _locked(member_id, if_match)
    _count_read(user, member)
    return member


def _count_read(user: AppUser, member: TeamMember) -> None:
    """A change answers with the whole profile, even when it changes nothing."""
    guard_sensitive_read(actor_id=user.pk, resource_type="team_member", record_ids=[member.pk])


def _locked(member_id: uuid.UUID, if_match: IfMatch) -> TeamMember:
    member = TeamMember.objects.select_for_update(no_key=True, of=("self",)).filter(pk=member_id).first()
    if member is None:
        raise NotFoundError()
    if_match.check(member.version)
    return member


def create_member(user: AppUser, draft: MemberDraft, now: datetime | None = None) -> TeamMember:
    now = now or timezone.now()
    decision = authorize(user, Action.TEAM_MANAGE, AuthorizationContext(now=now))
    hold_accounts(user)
    member = TeamMember.objects.create(name=draft.name, active_until=draft.active_until, created_at=now, updated_at=now)
    record_success(user, decision, "team.member.create", "team_member", member.pk)
    return member


def update_member(
    user: AppUser, member_id: uuid.UUID, changes: Mapping[str, Any], if_match: IfMatch, now: datetime | None = None
) -> TeamMember:
    now = now or timezone.now()
    decision = authorize(user, Action.TEAM_MANAGE, AuthorizationContext(now=now))
    member = _held(user, member_id, if_match)
    member.require_active()
    member.save_revision(apply_changes(member, changes, ("name", "active_until")), now)
    record_success(user, decision, "team.member.update", "team_member", member.pk)
    return member


def link_account(
    user: AppUser, member_id: uuid.UUID, user_id: uuid.UUID | None, if_match: IfMatch, now: datetime | None = None
) -> TeamMember:
    """Choose the sign-in account behind a profile, or remove it with None.

    An account that other records already know through this profile stays: another account would take over that
    person's work and history.
    """
    now = now or timezone.now()
    decision = authorize(user, Action.TEAM_LINK_ACCOUNT, AuthorizationContext(now=now))
    accounts = hold_accounts(user, user_id)
    member = _locked(member_id, if_match)
    _count_read(user, member)
    member.require_active()
    if user_id == member.user_id:
        return member
    with elevated(user):
        if member.user_id is not None and _is_named(member):
            raise ConflictError("Other records name this person. Archive the profile and add a new one instead.")
    account = accounts.get(user_id) if user_id is not None else None
    if user_id is not None and (account is None or account.access_refusal() is not None):
        raise ValidationError(ACCOUNT_CLOSED)
    member.user = account
    try:
        with transaction.atomic():
            member.save_revision(["user"], now)
    except IntegrityError as error:
        if not is_duplicate(error):
            raise
        raise ConflictError(ACCOUNT_TAKEN) from None
    record_success(
        user, decision, "team.member.link", "team_member", member.pk, {"account_id": str(user_id) if user_id else ""}
    )
    return member


def archive_member(
    user: AppUser, member_id: uuid.UUID, reason: str, if_match: IfMatch, now: datetime | None = None
) -> TeamMember:
    now = now or timezone.now()
    decision = authorize(user, Action.TEAM_MANAGE, AuthorizationContext(now=now))
    member = _held(user, member_id, if_match)
    member.archive(user, reason, now)
    record_success(user, decision, "team.member.archive", "team_member", member.pk)
    return member


def restore_member(user: AppUser, member_id: uuid.UUID, if_match: IfMatch, now: datetime | None = None) -> TeamMember:
    now = now or timezone.now()
    decision = authorize(user, Action.TEAM_MANAGE, AuthorizationContext(now=now))
    member = _held(user, member_id, if_match)
    member.restore(now)
    record_success(user, decision, "team.member.restore", "team_member", member.pk)
    return member


def delete_member(user: AppUser, member_id: uuid.UUID, if_match: IfMatch, now: datetime | None = None) -> None:
    decision = authorize(user, Action.TEAM_DELETE, AuthorizationContext(now=now or timezone.now()))
    hold_accounts(user)
    member = _locked(member_id, if_match)
    if member.archived_at is None:
        raise ConflictError("Archive this team member before deleting them.")
    with elevated(user):
        if _is_named(member):
            raise ConflictError(STILL_NAMED)
    try:
        with transaction.atomic():
            member.delete()
    except (ProtectedError, IntegrityError):
        raise ConflictError(STILL_NAMED) from None
    record_success(user, decision, "team.member.delete", "team_member", member_id)
