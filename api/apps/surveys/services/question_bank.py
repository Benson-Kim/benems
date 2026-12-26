"""Questions kept for use in many surveys. A new wording is a new version, so surveys that used the old one keep it."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from functools import reduce
from operator import or_

from django.db.models import Q

from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError
from apps.platform.records import VersionGuard
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.surveys.domain.questions import Question
from apps.surveys.domain.text import clean_label
from apps.surveys.models import MAX_TITLE, QuestionBankItem, QuestionBankItemVersion
from apps.surveys.services.context import Caller, Scope, find, lock_container, reading, writing
from apps.surveys.services.definitions import QUESTION

ITEM = "question_bank_item"
_WHAT = "Question"
_BY_NAME = Keyset("question-bank", ("name", "id"))
_NEWEST = Keyset("question-bank-versions", ("-number", "id"))


@dataclass(frozen=True, slots=True)
class BankItem:
    item: QuestionBankItem
    latest: QuestionBankItemVersion


def _with_latest(items: list[QuestionBankItem]) -> list[BankItem]:
    # By the numbers already read: a question can be reworded between the two queries.
    wanted = (Q(item=item, number=item.latest_number) for item in items)
    versions = QuestionBankItemVersion.objects.filter(reduce(or_, wanted, Q(pk__in=[])))
    latest = {(version.item_id, version.number): version for version in versions}
    return [BankItem(item, latest[item.pk, item.latest_number]) for item in items]


def _name(name: str) -> str:
    return clean_label(name, what="The name", longest=MAX_TITLE)


def _add_version(item: QuestionBankItem, question: Question, caller: Caller) -> QuestionBankItemVersion:
    return QuestionBankItemVersion.objects.create(
        item=item,
        number=item.latest_number,
        question=QUESTION.dump_python(question, mode="json"),
        created_by=caller.user,
        created_at=caller.now,
    )


def _to_change(caller: Caller, item_id: uuid.UUID, expected: VersionGuard) -> tuple[QuestionBankItem, PolicyDecision]:
    decision = caller.authorize(Action.SURVEY_MANAGE, Scope.of(find(QuestionBankItem.objects.all(), item_id, _WHAT)))
    item = lock_container(QuestionBankItem.objects.all(), item_id, _WHAT)
    expected.check(item.version)
    return item, decision


def list_items(
    user: AppUser, *, kind: str | None, archived: bool, cursor: str | None, limit: int, now: datetime
) -> CursorPage[BankItem]:
    with reading(user, now) as caller:
        rows = QuestionBankItem.objects.filter(
            caller.within_reach(Action.SURVEY_VIEW, shared=True), archived_at__isnull=not archived
        )
        if kind is not None:
            rows = rows.filter(kind=kind)
        page = cursor_page(rows, _BY_NAME, cursor=cursor, limit=limit)
        return CursorPage(_with_latest(page.items), page.next_cursor)


def get_item(user: AppUser, item_id: uuid.UUID, *, now: datetime) -> BankItem:
    with reading(user, now) as caller:
        rows = QuestionBankItem.objects.filter(caller.within_reach(Action.SURVEY_VIEW, shared=True))
        return _with_latest([find(rows, item_id, _WHAT)])[0]


def list_versions(
    user: AppUser, item_id: uuid.UUID, *, cursor: str | None, limit: int, now: datetime
) -> CursorPage[QuestionBankItemVersion]:
    with reading(user, now) as caller:
        rows = QuestionBankItem.objects.filter(caller.within_reach(Action.SURVEY_VIEW, shared=True))
        versions = QuestionBankItemVersion.objects.filter(item=find(rows, item_id, _WHAT))
        return cursor_page(versions, _NEWEST, cursor=cursor, limit=limit)


def create_item(user: AppUser, *, name: str, question: Question, scope: Scope, now: datetime) -> BankItem:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SURVEY_MANAGE, scope)
        item = QuestionBankItem.objects.create(
            name=_name(name),
            kind=question.kind,
            scope_type=scope.type.value,
            scope_id=scope.id,
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        latest = _add_version(item, question, caller)
        caller.finish(decision, "survey.question.create", ITEM, item.pk, {"kind": item.kind})
        return BankItem(item, latest)


def rename_item(user: AppUser, item_id: uuid.UUID, name: str, *, expected: VersionGuard, now: datetime) -> BankItem:
    with writing(user, now) as caller:
        item, decision = _to_change(caller, item_id, expected)
        item.require_active()
        changed = item.apply({"name": _name(name)})
        if changed:
            item.save_revision(changed, now)
        caller.finish(decision, "survey.question.rename", ITEM, item.pk)
        return _with_latest([item])[0]


def reword_item(
    user: AppUser, item_id: uuid.UUID, question: Question, *, expected: VersionGuard, now: datetime
) -> BankItem:
    with writing(user, now) as caller:
        item, decision = _to_change(caller, item_id, expected)
        item.require_active()
        if question.kind != item.kind:
            raise ConflictError("A question keeps its kind. Add another question for a different kind of answer.")
        item.latest_number += 1
        item.save_revision(("latest_number",), now)
        latest = _add_version(item, question, caller)
        caller.finish(decision, "survey.question.reword", ITEM, item.pk, {"number": latest.number})
        return BankItem(item, latest)


def archive_item(user: AppUser, item_id: uuid.UUID, reason: str, *, expected: VersionGuard, now: datetime) -> BankItem:
    with writing(user, now) as caller:
        item, decision = _to_change(caller, item_id, expected)
        item.archive(user, reason, now)
        caller.finish(decision, "survey.question.archive", ITEM, item.pk)
        return _with_latest([item])[0]


def restore_item(user: AppUser, item_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> BankItem:
    with writing(user, now) as caller:
        item, decision = _to_change(caller, item_id, expected)
        item.restore(now)
        caller.finish(decision, "survey.question.restore", ITEM, item.pk)
        return _with_latest([item])[0]
