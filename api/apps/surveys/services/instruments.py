"""Questionnaires and their versions. A published version never changes: editing it starts the next one."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from django.db import IntegrityError, transaction
from django.db.models import Max

from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.records import VersionGuard, breaks
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.enums import VersionStatus
from apps.surveys.domain.soundness import Problem, problems_of, require_sound
from apps.surveys.models import QuestionBankItem, QuestionBankItemVersion, SurveyInstrument, SurveyInstrumentVersion
from apps.surveys.services.context import Caller, Scope, find, lock_container, reading, writing
from apps.surveys.services.definitions import DEFINITION

INSTRUMENT = "survey_instrument"
_WHAT = "Survey"
_CODE = re.compile(r"[A-Z][A-Z0-9-]{1,31}")
_BY_TITLE = Keyset("survey-instruments", ("title", "id"))


@dataclass(frozen=True, slots=True)
class Instrument:
    row: SurveyInstrument
    # Newest first.
    versions: list[SurveyInstrumentVersion]

    @property
    def draft(self) -> SurveyInstrumentVersion | None:
        return next((version for version in self.versions if version.status == VersionStatus.DRAFT.value), None)


def _with_versions(rows: list[SurveyInstrument]) -> list[Instrument]:
    """Without the definitions, which are read one version at a time."""
    versions = SurveyInstrumentVersion.objects.filter(instrument__in=rows).defer("definition")
    by_instrument: dict[uuid.UUID, list[SurveyInstrumentVersion]] = {row.pk: [] for row in rows}
    for version in versions.order_by("-template_version"):
        by_instrument[version.instrument_id].append(version)
    return [Instrument(row, by_instrument[row.pk]) for row in rows]


def _load(instrument_id: uuid.UUID) -> Instrument:
    return _with_versions([SurveyInstrument.objects.get(pk=instrument_id)])[0]


def _require_known_questions(caller: Caller, definition: Definition) -> None:
    """Every question said to come from the bank does, from a part of it the author can see."""
    wanted = {uuid.UUID(question.bank_version_id) for question in definition.questions if question.bank_version_id}
    if not wanted:
        return
    items = QuestionBankItem.objects.filter(caller.within_reach(Action.SURVEY_VIEW, shared=True))
    if QuestionBankItemVersion.objects.filter(pk__in=wanted, item__in=items).count() != len(wanted):
        raise ValidationError("A question names a question bank version that is not there.")


def _write_draft(caller: Caller, version: SurveyInstrumentVersion, definition: Definition) -> None:
    _require_known_questions(caller, definition)
    version.title = definition.title
    version.question_count = len(definition.questions)
    content = DEFINITION.dump_python(definition, mode="json")
    if not definition.steps:
        # An earlier release refuses a survey with a part it does not know, even an empty one.
        del content["steps"]
    version.definition = content
    version.save()


def _to_change(
    caller: Caller, instrument_id: uuid.UUID, expected: VersionGuard
) -> tuple[SurveyInstrument, PolicyDecision]:
    decision = caller.authorize(
        Action.SURVEY_MANAGE, Scope.of(find(SurveyInstrument.objects.all(), instrument_id, _WHAT))
    )
    row = lock_container(SurveyInstrument.objects.all(), instrument_id, _WHAT)
    expected.check(row.version)
    return row, decision


def _draft_of(row: SurveyInstrument) -> SurveyInstrumentVersion:
    draft = row.versions.filter(status=VersionStatus.DRAFT.value).first()
    if draft is None:
        raise ConflictError("This survey has no draft. Change it first, which starts the next version.")
    return draft


def _checked_code(code: str) -> str:
    code = code.strip().upper()
    if not _CODE.fullmatch(code):
        raise ValidationError("A survey's code has 2 to 32 letters, digits and dashes, and starts with a letter.")
    return code


def _create(caller: Caller, code: str, scope: Scope, definition: Definition) -> SurveyInstrument:
    try:
        with transaction.atomic():
            row = SurveyInstrument.objects.create(
                code=_checked_code(code),
                title=definition.title,
                scope_type=scope.type.value,
                scope_id=scope.id,
                created_by=caller.user,
                created_at=caller.now,
                updated_at=caller.now,
            )
    except IntegrityError as error:
        if breaks(error, "surveys_instrument_unique_code"):
            raise ConflictError("Another survey already has this code.") from None
        raise
    draft = SurveyInstrumentVersion(instrument=row, template_version=1, created_by=caller.user, created_at=caller.now)
    _write_draft(caller, draft, definition)
    return row


def list_instruments(user: AppUser, *, cursor: str | None, limit: int, now: datetime) -> CursorPage[Instrument]:
    with reading(user, now) as caller:
        rows = SurveyInstrument.objects.filter(caller.within_reach(Action.SURVEY_VIEW, shared=True))
        page = cursor_page(rows, _BY_TITLE, cursor=cursor, limit=limit)
        return CursorPage(_with_versions(page.items), page.next_cursor)


def get_instrument(user: AppUser, instrument_id: uuid.UUID, *, now: datetime) -> Instrument:
    with reading(user, now) as caller:
        rows = SurveyInstrument.objects.filter(caller.within_reach(Action.SURVEY_VIEW, shared=True))
        return _with_versions([find(rows, instrument_id, _WHAT)])[0]


def get_version(
    user: AppUser, instrument_id: uuid.UUID, version_id: uuid.UUID, *, now: datetime
) -> SurveyInstrumentVersion:
    with reading(user, now) as caller:
        rows = SurveyInstrument.objects.filter(caller.within_reach(Action.SURVEY_VIEW, shared=True))
        return find(find(rows, instrument_id, _WHAT).versions.all(), version_id, "Survey version")


def create_instrument(user: AppUser, *, code: str, scope: Scope, definition: Definition, now: datetime) -> Instrument:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SURVEY_MANAGE, scope)
        row = _create(caller, code, scope, definition)
        caller.finish(decision, "survey.instrument.create", INSTRUMENT, row.pk, {"code": row.code})
        return _load(row.pk)


def save_draft(
    user: AppUser, instrument_id: uuid.UUID, definition: Definition, *, expected: VersionGuard, now: datetime
) -> Instrument:
    with writing(user, now) as caller:
        row, decision = _to_change(caller, instrument_id, expected)
        draft = row.versions.filter(status=VersionStatus.DRAFT.value).first()
        if draft is None:
            latest = row.versions.aggregate(latest=Max("template_version"))["latest"] or 0
            draft = SurveyInstrumentVersion(
                instrument=row, template_version=latest + 1, created_by=user, created_at=now
            )
        _write_draft(caller, draft, definition)
        row.title = definition.title
        row.save_revision(("title",), now)
        caller.finish(
            decision, "survey.instrument.save_draft", INSTRUMENT, row.pk, {"template_version": draft.template_version}
        )
        return _load(row.pk)


def discard_draft(user: AppUser, instrument_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> Instrument:
    with writing(user, now) as caller:
        row, decision = _to_change(caller, instrument_id, expected)
        draft = _draft_of(row)
        before = row.versions.exclude(pk=draft.pk).order_by("-template_version").first()
        if before is None:
            raise ConflictError("This is the survey's only version, so it cannot be discarded.")
        number = draft.template_version
        draft.delete()
        row.title = before.title
        row.save_revision(("title",), now)
        caller.finish(decision, "survey.instrument.discard_draft", INSTRUMENT, row.pk, {"template_version": number})
        return _load(row.pk)


def check_definition(user: AppUser, definition: Definition, *, now: datetime) -> tuple[Problem, ...]:
    with reading(user, now) as caller:
        _require_known_questions(caller, definition)
    return problems_of(definition)


def publish(user: AppUser, instrument_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> Instrument:
    with writing(user, now) as caller:
        row, decision = _to_change(caller, instrument_id, expected)
        draft = _draft_of(row)
        definition = DEFINITION.validate_python(draft.definition)
        _require_known_questions(caller, definition)
        require_sound(definition)
        draft.publish(user, now)
        row.save_revision((), now)
        caller.finish(
            decision, "survey.instrument.publish", INSTRUMENT, row.pk, {"template_version": draft.template_version}
        )
        return _load(row.pk)


def retire_version(
    user: AppUser, instrument_id: uuid.UUID, version_id: uuid.UUID, *, expected: VersionGuard, now: datetime
) -> Instrument:
    """Campaigns already open with it carry on. No new one can use it."""
    with writing(user, now) as caller:
        row, decision = _to_change(caller, instrument_id, expected)
        version = find(row.versions.all(), version_id, "Survey version")
        version.retire(user, now)
        row.save_revision((), now)
        caller.finish(
            decision, "survey.instrument.retire", INSTRUMENT, row.pk, {"template_version": version.template_version}
        )
        return _load(row.pk)


def clone(
    user: AppUser, instrument_id: uuid.UUID, version_id: uuid.UUID, *, code: str, scope: Scope, now: datetime
) -> Instrument:
    """A new survey that starts as a copy of one version of another."""
    with writing(user, now) as caller:
        rows = SurveyInstrument.objects.filter(caller.within_reach(Action.SURVEY_VIEW, shared=True))
        source = find(find(rows, instrument_id, _WHAT).versions.all(), version_id, "Survey version")
        decision = caller.authorize(Action.SURVEY_MANAGE, scope)
        row = _create(caller, code, scope, DEFINITION.validate_python(source.definition))
        caller.finish(
            decision, "survey.instrument.clone", INSTRUMENT, row.pk, {"code": row.code, "copied_from": str(source.pk)}
        )
        return _load(row.pk)
