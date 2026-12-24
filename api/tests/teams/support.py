"""Builds members, duties and tasks the way people do: through the services and the API."""

from __future__ import annotations

import itertools
import json
import threading
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.utils import timezone

from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.platform.http.etag import IfMatch
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.erasure import decide_erasure, request_erasure
from apps.teams.domain.enums import DutyType, TaskCommand
from apps.teams.models import DutyAssignment, Task, TeamMember
from apps.teams.services import duties, members, tasks
from tests.conftest import grant, register_scope

REASON = "A reason worth recording"
_serial = itertools.count(1)
_WORDS = ("Amani", "Baraka", "Chiku", "Dalila", "Ekon", "Faraji", "Ghanima", "Hasani", "Imara", "Jabari")


def match(version: int) -> IfMatch:
    return IfMatch(frozenset({f'"{version}"'}))


def person(*roles: Role) -> AppUser:
    user = AppUser.objects.create_user(f"person{next(_serial)}@example.invalid", must_enroll_mfa=False)
    for role in roles:
        grant(user, role)
    return AppUser.objects.get(pk=user.pk)


def scoped(role: Role, scope: ScopeNode, **extra: Any) -> AppUser:
    user = person()
    grant(user, role, ScopeType(scope.kind), scope_id=scope.pk, scope_ref=scope.name, **extra)
    return AppUser.objects.get(pk=user.pk)


def a_name() -> str:
    number = next(_serial)
    return f"{_WORDS[number % len(_WORDS)]} Tester{number}"


@dataclass(slots=True)
class Team:
    """The people who run the team, two events and a retreat session of the first."""

    manager: AppUser
    admin: AppUser
    event: ScopeNode
    other_event: ScopeNode
    session: ScopeNode
    school: ScopeNode

    def member(self, name: str = "", **fields: Any) -> TeamMember:
        new = members.NewMember(name=name or a_name(), **fields)
        return members.create_member(self.manager, new, now=timezone.now()).member

    def member_with_account(self, account: AppUser | None = None, **fields: Any) -> TeamMember:
        member = self.member(**fields)
        return self.link(member, account or person(Role.MISSION_TEAM_MEMBER))

    def link(self, member: TeamMember, account: AppUser) -> TeamMember:
        return members.link_account(
            self.admin, member.pk, account.pk, expected=match(member.version), now=timezone.now()
        ).member

    def archived(self, member: TeamMember | None = None) -> TeamMember:
        chosen = member or self.member()
        return members.archive_member(
            self.manager, chosen.pk, REASON, expected=match(chosen.version), now=timezone.now()
        ).member

    def duty(self, member: TeamMember | None = None, **fields: Any) -> DutyAssignment:
        new = duties.NewDuty(member_id=(member or self.member()).pk, duty=DutyType.TRANSPORT, **fields)
        return duties.create_duty(self.manager, new, now=timezone.now()).duty

    def task(self, owner: TeamMember | None = None, **fields: Any) -> Task:
        new = tasks.NewTask(title=fields.pop("title", "Book the bus"), owner_id=(owner or self.member()).pk, **fields)
        return tasks.create_task(self.manager, new, now=timezone.now()).task

    def move(self, task: Task, command: TaskCommand, by: AppUser | None = None, reason: str = REASON) -> Task:
        return tasks.transition_task(
            by or self.manager, task.pk, command, reason, expected=match(task.version), now=timezone.now()
        ).task


def new_team() -> Team:
    event = register_scope(ScopeType.EVENT, f"Mission {next(_serial)}")
    return Team(
        manager=person(Role.LEADERSHIP_COORDINATOR),
        admin=person(Role.SYSTEM_ADMIN),
        event=event,
        other_event=register_scope(ScopeType.EVENT, f"Outreach {next(_serial)}"),
        session=register_scope(ScopeType.RETREAT_SESSION, f"Session {next(_serial)}", parent=event),
        school=register_scope(ScopeType.SCHOOL, f"School {next(_serial)}"),
    )


def fresh[M: (TeamMember, DutyAssignment, Task)](row: M) -> M:
    with rls_transaction(SYSTEM_CONTEXT):
        return type(row)._default_manager.get(pk=row.pk)


def account_of(member: TeamMember) -> AppUser:
    assert member.user_id is not None
    return AppUser.objects.get(pk=member.user_id)


def erase(team: Team, kind: str, subject_id: uuid.UUID) -> None:
    """Needs a directory for the restore controls."""
    second = person(Role.SYSTEM_ADMIN)
    now = timezone.now()
    request = request_erasure(team.admin, kind, subject_id, REASON, now=now)
    decide_erasure(second, request.pk, approve=True, now=now)
    call_command("kh_run_erasures")
    with rls_transaction(SYSTEM_CONTEXT):
        request.refresh_from_db()
    assert request.status == "completed"


def send(
    client: Client,
    method: str,
    path: str,
    body: object | None = None,
    *,
    version: int | None = None,
    key: str | None = None,
) -> Any:
    headers = {"Idempotency-Key": key or uuid.uuid4().hex}
    if version is not None:
        headers["If-Match"] = f'"{version}"'
    text = json.dumps(body if body is not None else {}, default=str)
    return client.generic(method, f"/api/v1/{path}", text, content_type="application/json", headers=headers)


def run_together(work: Sequence[Callable[[], object]]) -> list[str]:
    """Run every piece of work on its own connection from one starting line. Gives "ok" or the error's name."""
    barrier = threading.Barrier(len(work))
    outcomes = ["missing"] * len(work)

    def run(index: int, one: Callable[[], object]) -> None:
        try:
            connection.ensure_connection()
            barrier.wait(timeout=20)
            one()
            outcomes[index] = "ok"
        except Exception as error:
            outcomes[index] = type(error).__name__
        finally:
            connection.close()

    threads = [threading.Thread(target=run, args=(index, one)) for index, one in enumerate(work)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return outcomes
