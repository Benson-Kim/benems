from __future__ import annotations

from apps.identity.api.routing import Route
from apps.platform.api.compose import api_route
from apps.teams.api.views import members, tasks

ROUTES: tuple[Route, ...] = (
    api_route("team-members", "team-members", GET=members.list_members, POST=members.create_member),
    api_route(
        "team-members/{member_id}",
        "team-member",
        GET=members.get_member,
        PATCH=members.update_member,
        DELETE=members.delete_member,
    ),
    api_route("team-members/{member_id}/account", "team-member-account", PUT=members.link_account),
    api_route("team-members/{member_id}/archive", "team-member-archive", POST=members.archive_member),
    api_route("team-members/{member_id}/restore", "team-member-restore", POST=members.restore_member),
    api_route("tasks", "tasks", GET=tasks.list_tasks, POST=tasks.create_task),
    api_route("tasks/{task_id}", "task", GET=tasks.get_task, PATCH=tasks.update_task),
    api_route("tasks/{task_id}/transitions", "task-transitions", POST=tasks.move_task),
    api_route("tasks/{task_id}/history", "task-history", GET=tasks.task_history),
)
