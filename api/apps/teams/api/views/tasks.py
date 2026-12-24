from __future__ import annotations

import uuid

from django.http import HttpRequest, JsonResponse

from apps.identity.api.decorators import current_user
from apps.identity.api.endpoints import in_actor_transaction, reads, versioned_response, writes
from apps.identity.api.routing import EndpointSpec, parse_body, parse_query, respond
from apps.identity.api.schemas import CursorQuery
from apps.identity.domain.policy import Action
from apps.platform.http.etag import if_match
from apps.teams.api import schemas as s
from apps.teams.api.presenters import change_response, task_response
from apps.teams.selectors import tasks as selectors
from apps.teams.services import tasks


@in_actor_transaction
def _read_task(request: HttpRequest, task_id: uuid.UUID, /, **_: object) -> JsonResponse:
    task = selectors.get_task(current_user(request), task_id)
    return versioned_response(task_response(task), task.version)


@reads(
    None,
    EndpointSpec(
        "listTasks",
        "Tasks in the scopes you manage, and your own tasks, newest first.",
        "tasks",
        s.TaskListResponse,
        query=s.TaskQuery,
        errors=(403,),
    ),
    sensitive=False,
)
@in_actor_transaction
def list_tasks(request: HttpRequest) -> JsonResponse:
    query = parse_query(request, s.TaskQuery)
    page = selectors.list_tasks(
        current_user(request), cursor=query.cursor, limit=query.limit, event_id=query.event_id, state=query.state
    )
    return respond(s.TaskListResponse(items=[task_response(item) for item in page.items], next_cursor=page.next_cursor))


@writes(
    Action.TEAM_MANAGE,
    EndpointSpec(
        "createTask",
        "Add a task to an event or to the organization.",
        "tasks",
        s.TaskResponse,
        status=201,
        request=s.TaskCreate,
    ),
    recall=_read_task,
    sensitive=False,
)
def create_task(request: HttpRequest) -> JsonResponse:
    body = parse_body(request, s.TaskCreate)
    draft = tasks.TaskDraft(
        title=body.title,
        description=body.description,
        owner_id=body.owner_id,
        collaborator_ids=tuple(body.collaborator_ids),
        event_id=body.event_id,
        due=body.due,
        required_for_event=body.required_for_event,
    )
    task = tasks.create_task(current_user(request), draft)
    return versioned_response(task_response(task), task.version, status=201)


@reads(
    None, EndpointSpec("getTask", "One task.", "tasks", s.TaskResponse, errors=(403, 404)), etag=True, sensitive=False
)
def get_task(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    return _read_task(request, task_id)


@writes(
    Action.TEAM_MANAGE,
    EndpointSpec(
        "updateTask", "Change a task's details.", "tasks", s.TaskResponse, request=s.TaskUpdate, errors=(404,)
    ),
    recall=_read_task,
    versioned=True,
    sensitive=False,
)
def update_task(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TaskUpdate)
    task = tasks.update_task(current_user(request), task_id, body.sent(), if_match(request))
    return versioned_response(task_response(task), task.version)


@writes(
    None,
    EndpointSpec(
        "moveTask",
        "Start, block, complete, cancel or reopen a task.",
        "tasks",
        s.TaskResponse,
        request=s.TaskTransition,
        errors=(404,),
    ),
    recall=_read_task,
    versioned=True,
    sensitive=False,
)
def move_task(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    body = parse_body(request, s.TaskTransition)
    task = tasks.move_task(current_user(request), task_id, body.command, body.reason, if_match(request))
    return versioned_response(task_response(task), task.version)


@reads(
    None,
    EndpointSpec(
        "listTaskHistory",
        "Who changed a task and how, oldest first.",
        "tasks",
        s.TaskHistoryResponse,
        query=CursorQuery,
        errors=(403, 404),
    ),
    sensitive=False,
)
@in_actor_transaction
def task_history(request: HttpRequest, task_id: uuid.UUID) -> JsonResponse:
    query = parse_query(request, CursorQuery)
    page = selectors.task_history(current_user(request), task_id, cursor=query.cursor, limit=query.limit)
    return respond(
        s.TaskHistoryResponse(items=[change_response(item) for item in page.items], next_cursor=page.next_cursor)
    )
