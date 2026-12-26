"""Adding, changing, archiving and deleting team members, and linking them to accounts."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import ForeignObjectRel, Q

from apps.identity.domain.policy import Action
from apps.identity.models import AppUser
from apps.platform.domain.errors import NotFoundError, ValidationError
from apps.platform.http.etag import IfMatch
from apps.retention.services.legal_holds import is_held
from apps.teams.domain import rules
from apps.teams.domain.enums import TeamVolunteerRole
from apps.teams.domain.errors import (
    AccountLinkError,
    DuplicateGraduateError,
    DuplicateMemberNameError,
    MemberArchivedError,
    MemberHeldError,
    MemberInUseError,
    MemberNotArchivedError,
)
from apps.teams.models import TaskChange, TeamMember, TeamMemberVolunteerRole
from apps.teams.services.context import MEMBER, Caller, broke, finish, hold, linking, visible_members, writing
from apps.teams.services.queries import MemberView, member_view

ONE_CURRENT_NAME = "teams_member_one_current_name"
ONE_GRADUATE = "teams_teammember_graduate_id_key"
ONE_ACCOUNT = "teams_teammember_user_id_key"


@dataclass(frozen=True, slots=True)
class NewMember:
    name: str
    county: str = ""
    since: date | None = None
    active_until: date | None = None
    on_leave: bool = False
    graduate_id: uuid.UUID | None = None
    volunteer_roles: Collection[TeamVolunteerRole] = field(default_factory=tuple)


def _refuse_duplicates(member: TeamMember) -> None:
    others = TeamMember.objects.exclude(pk=member.pk)
    if member.archived_at is None and others.filter(name_key=member.name_key, archived_at__isnull=True).exists():
        raise DuplicateMemberNameError()
    if member.graduate_id is not None and others.filter(graduate_id=member.graduate_id).exists():
        raise DuplicateGraduateError()


def _save(caller: Caller, member: TeamMember, *, insert: bool = False) -> None:
    with caller.elevated():
        _refuse_duplicates(member)
        try:
            with transaction.atomic():
                member.save(force_insert=insert)
        except IntegrityError as error:
            # The same name or link was saved between the check and this row.
            if broke(error, ONE_CURRENT_NAME):
                raise DuplicateMemberNameError() from None
            if broke(error, ONE_GRADUATE):
                raise DuplicateGraduateError() from None
            if broke(error, ONE_ACCOUNT):
                raise AccountLinkError("That account is already linked to another team member.") from None
            raise


def _set_roles(caller: Caller, member: TeamMember, roles: Collection[TeamVolunteerRole]) -> None:
    wanted = {role.value for role in roles}
    with caller.elevated():
        held = set(member.volunteer_roles.values_list("role", flat=True))
        member.volunteer_roles.filter(role__in=held - wanted).delete()
        TeamMemberVolunteerRole.objects.bulk_create(
            TeamMemberVolunteerRole(member=member, role=role) for role in sorted(wanted - held)
        )


def _locked(
    caller: Caller,
    member_id: uuid.UUID,
    action: Action,
    expected: IfMatch,
    *,
    joining: Mapping[str, Collection[uuid.UUID]] | None = None,
) -> TeamMember:
    """The member, held for change by someone who may still see and change them, in the version they saw."""
    if not visible_members(caller).filter(pk=member_id).exists():
        raise NotFoundError("Team member not found.")
    caller.authorize(action)
    member = hold(caller, joining=joining, members=[member_id], changing_members=True).member(member_id)
    expected.check(member.version)
    return member


def _finish(
    caller: Caller, authority: rules.Authority, action: str, member: TeamMember, metadata: Mapping[str, Any]
) -> MemberView:
    view = member_view(caller, member)
    finish(caller, authority, f"team.member.{action}", MEMBER, member.pk, metadata)
    return view


def create_member(user: AppUser, new: NewMember, *, now: datetime) -> MemberView:
    with writing(user, now) as caller:
        caller.authorize(Action.TEAM_MANAGE)
        hold(caller, joining=linking(new.graduate_id))
        authority = caller.authorize(Action.TEAM_MANAGE)
        rules.check_member_dates(new.since, new.active_until)
        member = TeamMember(
            county=new.county,
            since=new.since,
            active_until=new.active_until,
            on_leave=new.on_leave,
            graduate_id=new.graduate_id,
            created_by=user,
            updated_by=user,
            created_at=now,
            updated_at=now,
        )
        member.rename(rules.clean_member_name(new.name))
        _save(caller, member, insert=True)
        _set_roles(caller, member, new.volunteer_roles)
        return _finish(caller, authority, "create", member, {"volunteer_roles": len(set(new.volunteer_roles))})


def update_member(
    user: AppUser, member_id: uuid.UUID, changes: Mapping[str, Any], *, expected: IfMatch, now: datetime
) -> MemberView:
    """``changes`` holds only the fields to change, named as in ``NewMember``."""
    with writing(user, now) as caller:
        named = linking(changes.get("graduate_id"))
        member = _locked(caller, member_id, Action.TEAM_MANAGE, expected, joining=named)
        authority = caller.authorize(Action.TEAM_MANAGE)
        if member.archived_at is not None:
            raise MemberArchivedError()
        if not changes:
            raise ValidationError("Send at least one field to change.")
        columns = {name: value for name, value in changes.items() if name not in {"name", "volunteer_roles"}}
        for name, value in columns.items():
            setattr(member, name, value)
        if "name" in changes:
            member.rename(rules.clean_member_name(changes["name"]))
        rules.check_member_dates(member.since, member.active_until)
        member.touch(user, now)
        _save(caller, member)
        if "volunteer_roles" in changes:
            _set_roles(caller, member, changes["volunteer_roles"])
        return _finish(caller, authority, "update", member, {"fields": sorted(changes)})


def archive_member(user: AppUser, member_id: uuid.UUID, reason: str, *, expected: IfMatch, now: datetime) -> MemberView:
    """Their duties and tasks stay in their name until someone reassigns them."""
    with writing(user, now) as caller:
        member = _locked(caller, member_id, Action.TEAM_MANAGE, expected)
        authority = caller.authorize(Action.TEAM_MANAGE)
        if member.archived_at is not None:
            raise MemberArchivedError("This team member is already archived.")
        member.archive(reason, user, now)
        _save(caller, member)
        return _finish(caller, authority, "archive", member, {})


def restore_member(user: AppUser, member_id: uuid.UUID, *, expected: IfMatch, now: datetime) -> MemberView:
    with writing(user, now) as caller:
        if not visible_members(caller).filter(pk=member_id).exists():
            raise NotFoundError("Team member not found.")
        caller.authorize(Action.TEAM_MANAGE)
        held = hold(caller, joining={MEMBER: [member_id]}, members=[member_id], changing_members=True)
        member = held.member(member_id)
        expected.check(member.version)
        authority = caller.authorize(Action.TEAM_MANAGE)
        if member.archived_at is None:
            raise MemberNotArchivedError()
        member.restore(user, now)
        _save(caller, member)
        return _finish(caller, authority, "restore", member, {})


def _is_mentioned(member: TeamMember) -> bool:
    """Whether any record names them, in any app that has a foreign key to a member. Needs system rights."""
    links = [
        link
        for link in TeamMember._meta.get_fields(include_hidden=True)
        if isinstance(link, ForeignObjectRel) and link.related_model is not TeamMemberVolunteerRole
    ]
    return (
        any(link.field.model._base_manager.filter(**{link.field.name: member}).exists() for link in links)
        or TaskChange.objects.filter(Q(from_value=str(member.pk)) | Q(to_value=str(member.pk))).exists()
    )


def link_account(
    user: AppUser, member_id: uuid.UUID, account_id: uuid.UUID, *, expected: IfMatch, now: datetime
) -> MemberView:
    with writing(user, now) as caller:
        if not visible_members(caller).filter(pk=member_id).exists():
            raise NotFoundError("Team member not found.")
        caller.authorize(Action.ACCESS_GRANT)
        held = hold(
            caller,
            joining={MEMBER: [member_id], "user": [account_id]},
            accounts=[account_id],
            members=[member_id],
            changing_members=True,
        )
        member = held.member(member_id)
        expected.check(member.version)
        authority = caller.authorize(Action.ACCESS_GRANT)
        if member.archived_at is not None:
            raise MemberArchivedError()
        if member.user_id is not None:
            raise AccountLinkError("This team member already has an account. Unlink it first.")
        account = held.accounts.get(account_id)
        if account is None:
            raise NotFoundError("Account not found.")
        if account.access_refusal() is not None:
            raise AccountLinkError("That account cannot sign in, so it cannot be linked.")
        with caller.elevated():
            if TeamMember.objects.filter(user_id=account_id).exists():
                raise AccountLinkError("That account is already linked to another team member.")
            if member.last_user_id not in (None, account_id) and _is_mentioned(member):
                raise AccountLinkError(
                    "Records already name this team member, so only the account they had can be linked again. "
                    "For a different person, add a new team member."
                )
        member.link(account, user, now)
        _save(caller, member)
        return _finish(caller, authority, "account.link", member, {"user_id": str(account_id)})


def unlink_account(user: AppUser, member_id: uuid.UUID, *, expected: IfMatch, now: datetime) -> MemberView:
    """Works on an archived member too, who must have no account before they can be deleted. A member without
    records was linked by mistake at worst, and may be linked to any account afterwards."""
    with writing(user, now) as caller:
        member = _locked(caller, member_id, Action.ACCESS_GRANT, expected)
        authority = caller.authorize(Action.ACCESS_GRANT)
        if member.user_id is None:
            raise AccountLinkError("This team member has no account to unlink.")
        account_id = member.user_id
        with caller.elevated():
            is_mentioned = _is_mentioned(member)
        member.unlink(user, now, remember=is_mentioned)
        _save(caller, member)
        return _finish(caller, authority, "account.unlink", member, {"user_id": str(account_id)})


def delete_member(user: AppUser, member_id: uuid.UUID, *, expected: IfMatch, now: datetime) -> None:
    """For a record added by mistake. Anyone who ever had a duty or a task stays on the archived list."""
    with writing(user, now) as caller:
        if not visible_members(caller).filter(pk=member_id).exists():
            raise NotFoundError("Team member not found.")
        caller.authorize(Action.TEAM_DELETE)
        held = hold(
            caller,
            joining={MEMBER: [member_id]},
            with_legal_holds=True,
            members=[member_id],
            changing_members=True,
        )
        member = held.member(member_id)
        expected.check(member.version)
        authority = caller.authorize(Action.TEAM_DELETE)
        if member.archived_at is None:
            raise MemberNotArchivedError("Archive this team member before deleting them.")
        if member.user_id is not None:
            raise AccountLinkError("Unlink this team member's account before deleting them.")
        with caller.elevated():
            if is_held(MEMBER, member_id):
                raise MemberHeldError()
            if _is_mentioned(member):
                raise MemberInUseError()
            member.delete()
        finish(caller, authority, "team.member.delete", MEMBER, member_id, {}, reads=())
