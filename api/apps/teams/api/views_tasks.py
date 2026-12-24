from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse
from django.utils import timezone

from apps.identity.api.decorators import current_user, idempotent_endpoint, require_authenticated, require_policy
from apps.identity.api.routing import EndpointSpec, endpoint, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match, require_if_match, sends_etag, with_etag
from apps.teams.api import presenters
from apps.teams.api.common import TAG, team_reads, team_writes
from apps.teams.api.schemas import tasks as s
from apps.teams.services import queries, tasks
from apps.teams.services.queries import TaskView


def _receipt(view: TaskView, status: int = 200) -> JsonResponse:
    return with_etag(respond(presenters.task(view), status), view.task.version)


def _read(request: HttpRequest, task_id: uuid.UUID, /, **_: object) -> JsonResponse:
    return _receipt(queries.get_task(current_user(request), task_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "listTasks",
        "Tasks in the caller's scope, and those they own or collaborate on.",
        TAG,
        s.TaskListResponse,
        query=s.TaskQuery,
        errors=(428,),
    )
)
@require_authenticated
@team_reads
def list_tasks(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.TaskQuery)
    page = queries.list_tasks(
        current_user(request),
        queries.TaskFilters(**query.model_dump(exclude={"cursor", "limit"})),
        cursor=query.cursor,
        limit=query.limit,
        now=timezone.now(),
    )
    return respond(presenters.tasks(page))


@endpoint(
    EndpointSpec(
        "createTask",
        "Create a task for a team member.",
        TAG,
        s.TaskResponse,
        status=201,
        request=s.TaskCreate,
        errors=(404, 428),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@sends_etag
@idempotent_endpoint(recall=_read)
def create_task(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.TaskCreate)
    new = tasks.NewTask(**dict(body))
    return _receipt(tasks.create_task(current_user(request), new, now=timezone.now()), status=201)


@endpoint(EndpointSpec("getTask", "One task.", TAG, s.TaskResponse, errors=(404, 428)))
@require_authenticated
@team_reads
@sends_etag
def get_task(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    return _receipt(queries.get_task(current_user(request), task_id, now=timezone.now()))


@endpoint(
    EndpointSpec(
        "updateTask",
        "Change an open task or the people on it. Moving it to another event needs authority over both.",
        TAG,
        s.TaskResponse,
        request=s.TaskPatch,
        errors=(404,),
    )
)
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@require_if_match
@idempotent_endpoint(recall=_read)
def update_task(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TaskPatch)
    return _receipt(
        tasks.update_task(
            current_user(request), task_id, body.changes(), expected=if_match(request), now=timezone.now()
        )
    )


@endpoint(
    EndpointSpec(
        "transitionTask",
        "Start, block, complete, cancel or reopen a task. People on the task may do the first three.",
        TAG,
        s.TaskResponse,
        request=s.TaskTransition,
        errors=(404,),
    )
)
@require_authenticated
@team_writes
@require_if_match
@idempotent_endpoint(recall=_read)
def transition_task(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TaskTransition)
    return _receipt(
        tasks.transition_task(
            current_user(request),
            task_id,
            body.command,
            body.reason,
            expected=if_match(request),
            now=timezone.now(),
        )
    )


@endpoint(EndpointSpec("archiveTask", "Archive a task.", TAG, s.TaskResponse, request=s.TaskArchive, errors=(404,)))
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@require_if_match
@idempotent_endpoint(recall=_read)
def archive_task(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TaskArchive)
    return _receipt(
        tasks.archive_task(current_user(request), task_id, body.reason, expected=if_match(request), now=timezone.now())
    )


@endpoint(EndpointSpec("restoreTask", "Restore an archived task.", TAG, s.TaskResponse, errors=(404,)))
@require_authenticated
@team_writes
@require_policy(Action.TEAM_MANAGE)
@require_if_match
@idempotent_endpoint(recall=_read)
def restore_task(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    return _receipt(tasks.restore_task(current_user(request), task_id, expected=if_match(request), now=timezone.now()))


@endpoint(
    EndpointSpec(
        "getTaskHistory",
        "Who a task was given to and how it moved, newest first.",
        TAG,
        s.TaskHistoryListResponse,
        query=CursorQuery,
        errors=(404, 428),
    )
)
@require_authenticated
@team_reads
def get_task_history(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = queries.list_task_history(
        current_user(request), task_id, cursor=query.cursor, limit=query.limit, now=timezone.now()
    )
    return respond(presenters.history(page))
