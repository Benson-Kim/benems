from __future__ import annotations

from apps.identity.api.routing import Route
from apps.teams.api import views_duties, views_members, views_tasks

_MEMBER = ("team-members/<uuid:member_id>", "/api/v1/team-members/{member_id}")
_DUTY = ("duties/<uuid:duty_id>", "/api/v1/duties/{duty_id}")
_TASK = ("tasks/<uuid:task_id>", "/api/v1/tasks/{task_id}")

ROUTES: tuple[Route, ...] = (
    Route("team-summary", "/api/v1/team-summary", "team-summary", {"GET": views_members.get_summary}),
    Route("case-owners", "/api/v1/case-owners", "case-owners", {"GET": views_members.list_case_owners}),
    Route("team-members/me", "/api/v1/team-members/me", "my-team-member", {"GET": views_members.get_my_member}),
    Route(
        "team-members",
        "/api/v1/team-members",
        "team-members",
        {"GET": views_members.list_members, "POST": views_members.create_member},
    ),
    Route(
        *_MEMBER,
        "team-member",
        {
            "GET": views_members.get_member,
            "PATCH": views_members.update_member,
            "DELETE": views_members.delete_member,
        },
    ),
    Route(
        f"{_MEMBER[0]}/archive",
        f"{_MEMBER[1]}/archive",
        "team-member-archive",
        {"POST": views_members.archive_member},
    ),
    Route(
        f"{_MEMBER[0]}/restore",
        f"{_MEMBER[1]}/restore",
        "team-member-restore",
        {"POST": views_members.restore_member},
    ),
    Route(
        f"{_MEMBER[0]}/account-link",
        f"{_MEMBER[1]}/account-link",
        "team-member-account-link",
        {"POST": views_members.link_account, "DELETE": views_members.unlink_account},
    ),
    Route("duties", "/api/v1/duties", "duties", {"GET": views_duties.list_duties, "POST": views_duties.create_duty}),
    Route(*_DUTY, "duty", {"GET": views_duties.get_duty, "PATCH": views_duties.update_duty}),
    Route(f"{_DUTY[0]}/handover", f"{_DUTY[1]}/handover", "duty-handover", {"POST": views_duties.hand_over_duty}),
    Route("tasks", "/api/v1/tasks", "tasks", {"GET": views_tasks.list_tasks, "POST": views_tasks.create_task}),
    Route(*_TASK, "task", {"GET": views_tasks.get_task, "PATCH": views_tasks.update_task}),
    Route(f"{_TASK[0]}/transition", f"{_TASK[1]}/transition", "task-transition", {"POST": views_tasks.transition_task}),
    Route(f"{_TASK[0]}/archive", f"{_TASK[1]}/archive", "task-archive", {"POST": views_tasks.archive_task}),
    Route(f"{_TASK[0]}/restore", f"{_TASK[1]}/restore", "task-restore", {"POST": views_tasks.restore_task}),
    Route(f"{_TASK[0]}/history", f"{_TASK[1]}/history", "task-history", {"GET": views_tasks.get_task_history}),
)
