"""Sending a survey out: who gets it, on what terms, and for how long."""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.access import not_about
from apps.identity.domain.policy import Action, PolicyDecision
from apps.identity.domain.roles import ScopeType
from apps.identity.models import AppUser
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.records import VersionGuard
from apps.platform.services.audit import record_audit_event
from apps.platform.services.outbox import enqueue_outbox_event
from apps.platform.services.paging import CursorPage, Keyset, cursor_page
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.schools.services.access import reach_for
from apps.surveys.domain.definition import Definition
from apps.surveys.domain.enums import CampaignMode, CampaignStatus, VersionStatus
from apps.surveys.domain.figures import figure, filled, mentions
from apps.surveys.domain.limits import MAX_AUDIENCE, MIN_ANONYMOUS_GROUP
from apps.surveys.domain.questions import EvidenceReference
from apps.surveys.domain.results import rounded_count
from apps.surveys.domain.text import clean_label
from apps.surveys.models import (
    MAX_TITLE,
    SurveyAnonymousResponse,
    SurveyAssignment,
    SurveyCampaign,
    SurveyDraft,
    SurveyInstrument,
    SurveyInstrumentVersion,
    SurveySubmission,
)
from apps.surveys.services.context import (
    Caller,
    Scope,
    Step,
    before_locking,
    find,
    lock_container,
    reading,
    writing,
)
from apps.surveys.services.definitions import DEFINITION
from apps.surveys.services.figures import known_figures, words_for

CAMPAIGN = "survey_campaign"
_WHAT = "Campaign"
_NEWEST = Keyset("survey-campaigns", ("-created_at", "-id"))
MAX_GROUP = 1000


@dataclass(frozen=True, slots=True)
class Terms:
    title: str
    mode: CampaignMode
    min_k_anonymity: int
    closes_on: date


@dataclass(frozen=True, slots=True)
class Campaign:
    row: SurveyCampaign
    instrument_code: str
    # Exact, or a range while an anonymous campaign is open, so that nobody can watch one answer arrive.
    submitted: str


def _checked(values: Mapping[str, Any], today: date) -> dict[str, Any]:
    """The terms as they will be stored. Checked whole, because some limit each other."""
    kept = dict(values)
    kept["title"] = clean_label(kept["title"], what="The title", longest=MAX_TITLE)
    named = next((name for name in mentions(kept["title"]) if figure(name)), None)
    if named is not None:
        raise ValidationError(f"The title of a campaign takes no figure. Leave out “{{{named}}}”.")
    if kept["closes_on"] < today:
        raise ValidationError("The last day must not have passed.")
    fewest = MIN_ANONYMOUS_GROUP if kept["mode"] == CampaignMode.ANONYMOUS else 1
    if not fewest <= kept["min_k_anonymity"] <= MAX_GROUP:
        raise ValidationError(f"The smallest group shown must be from {fewest} to {MAX_GROUP} people.")
    return kept


def _version_of(campaign: SurveyCampaign) -> SurveyInstrumentVersion:
    return SurveyInstrumentVersion.objects.get(
        instrument_id=campaign.instrument_id, template_version=campaign.template_version
    )


def definition_of(campaign: SurveyCampaign) -> Definition:
    """The survey as people read it, with the figures it opened with."""
    return filled(DEFINITION.validate_python(_version_of(campaign).definition), campaign.figures)


def _submitted(rows: Collection[SurveyCampaign]) -> dict[uuid.UUID, int]:
    """Counted as the system: how many answered is no secret, even from those who may not see who."""
    counts = {row.pk: row.submitted_count for row in rows if row.submitted_count is not None}
    with rls_transaction(SYSTEM_CONTEXT):
        for row in rows:
            if row.pk not in counts:
                counts[row.pk] = 0 if row.status == CampaignStatus.DRAFT.value else count_answers(row)
    return counts


def count_answers(campaign: SurveyCampaign) -> int:
    answers = SurveyAnonymousResponse if campaign.is_anonymous else SurveySubmission
    return answers._default_manager.filter(campaign=campaign).count()


def _codes(rows: Collection[SurveyCampaign]) -> dict[uuid.UUID, str]:
    """Read as the system: a campaign can reach people whom its survey, kept by one school, is closed to."""
    with rls_transaction(SYSTEM_CONTEXT):
        used = SurveyInstrument.objects.filter(pk__in={row.instrument_id for row in rows})
        return dict(used.values_list("pk", "code"))


def _view(rows: list[SurveyCampaign]) -> list[Campaign]:
    counts = _submitted(rows)
    codes = _codes(rows)
    return [
        Campaign(
            row,
            codes[row.instrument_id],
            rounded_count(counts[row.pk])
            if row.is_anonymous and row.status == CampaignStatus.OPEN.value
            else str(counts[row.pk]),
        )
        for row in rows
    ]


def _visible(caller: Caller) -> QuerySet[SurveyCampaign]:
    """Someone at one school also sees the campaigns of the whole organization, which their graduates answer too."""
    shown = caller.within_reach(Action.SURVEY_VIEW, shared=True)
    return SurveyCampaign.objects.filter(shown)


def _to_change(caller: Caller, campaign_id: uuid.UUID, expected: VersionGuard) -> tuple[SurveyCampaign, PolicyDecision]:
    decision = caller.authorize(Action.SURVEY_MANAGE, Scope.of(find(_visible(caller), campaign_id, _WHAT)))
    row = lock_container(SurveyCampaign.objects.all(), campaign_id, _WHAT)
    expected.check(row.version)
    return row, decision


def list_campaigns(
    user: AppUser, *, status: CampaignStatus | None, cursor: str | None, limit: int, now: datetime
) -> CursorPage[Campaign]:
    with reading(user, now) as caller:
        rows = _visible(caller)
        if status is not None:
            rows = rows.filter(status=status.value)
        page = cursor_page(rows, _NEWEST, cursor=cursor, limit=limit)
        return CursorPage(_view(page.items), page.next_cursor)


def get_campaign(user: AppUser, campaign_id: uuid.UUID, *, now: datetime) -> Campaign:
    with reading(user, now) as caller:
        return _view([find(_visible(caller), campaign_id, _WHAT)])[0]


def _require_fit_for_anonymity(campaign: SurveyCampaign) -> None:
    if campaign.scope_type not in (ScopeType.SCHOOL.value, ScopeType.ORGANIZATION.value):
        raise ConflictError("An anonymous campaign must belong to a school or to the whole organization.")
    definition = definition_of(campaign)
    question = definition.telling_question
    if question is not None:
        wanted = "a file" if isinstance(question, EvidenceReference) else "an answer in people's own words"
        raise ConflictError(
            f"The question “{question.label}” asks for {wanted}, which can show who answered. "
            "Choose a survey without such questions, or keep the answers with names."
        )
    question = definition.optional_formality
    if question is not None:
        raise ConflictError(
            f"The question “{question.label}” may be skipped and has only one possible answer, so an anonymous "
            "campaign cannot ask it. Make it required, or give people another answer, such as declining."
        )


def create_campaign(
    user: AppUser, *, instrument_id: uuid.UUID, template_version: int, terms: Terms, scope: Scope, now: datetime
) -> Campaign:
    with writing(user, now) as caller:
        decision = caller.authorize(Action.SURVEY_MANAGE, scope)
        version = SurveyInstrumentVersion.objects.filter(
            instrument__in=SurveyInstrument.objects.filter(caller.within_reach(Action.SURVEY_VIEW, shared=True)),
            instrument_id=instrument_id,
            template_version=template_version,
            status=VersionStatus.PUBLISHED.value,
        ).first()
        if version is None:
            raise ValidationError("Choose a published version of a survey.")
        values = _checked({name: getattr(terms, name) for name in Terms.__dataclass_fields__}, timezone.localdate(now))
        row = SurveyCampaign(
            **{**values, "mode": terms.mode.value},
            instrument_id=instrument_id,
            template_version=template_version,
            scope_type=scope.type.value,
            scope_id=scope.id,
            created_by=user,
            created_at=now,
            updated_at=now,
        )
        known_figures(definition_of(row))
        if row.is_anonymous:
            _require_fit_for_anonymity(row)
        row.save(force_insert=True)
        caller.finish(decision, "survey.campaign.create", CAMPAIGN, row.pk, {"mode": row.mode})
        return _view([row])[0]


def update_campaign(
    user: AppUser, campaign_id: uuid.UUID, changes: Mapping[str, Any], *, expected: VersionGuard, now: datetime
) -> Campaign:
    """``changes`` holds only the terms to change."""
    with writing(user, now) as caller:
        row, decision = _to_change(caller, campaign_id, expected)
        row.require_draft()
        current = {name: getattr(row, name) for name in Terms.__dataclass_fields__}
        changed = row.apply(_checked({**current, **changes}, timezone.localdate(now)))
        if row.is_anonymous:
            _require_fit_for_anonymity(row)
        if changed:
            row.save_revision(changed, now)
        caller.finish(decision, "survey.campaign.update", CAMPAIGN, row.pk, {"fields": sorted(changed)})
        return _view([row])[0]


def delete_campaign(user: AppUser, campaign_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> None:
    with writing(user, now) as caller:
        row, decision = _to_change(caller, campaign_id, expected)
        row.require_draft()
        row.delete()
        caller.finish(decision, "survey.campaign.delete", CAMPAIGN, campaign_id)


def _can_answer() -> Q:
    """People with a portal account of their own that they can sign in with."""
    return Q(archived_at__isnull=True, merged_into__isnull=True, user__isnull=False, user__is_active=True)


def _audience(
    caller: Caller, campaign: SurveyCampaign, beneficiary_ids: Collection[uuid.UUID] | None
) -> QuerySet[Beneficiary]:
    """Whom the campaign goes to: those named, or else every graduate of its school or of the organization.

    The person opening it reaches each of them, and is never among them."""
    reach = reach_for(caller.user, Action.SURVEY_MANAGE, caller.now)
    people = Beneficiary.objects.filter(reach.filter("school_id"), not_about(caller.user), _can_answer())
    if campaign.scope_type == ScopeType.SCHOOL.value:
        people = people.filter(school=campaign.scope_id)
    elif campaign.scope_type == ScopeType.GRADUATE.value:
        people = people.filter(pk__in=[campaign.scope_id])
    elif campaign.scope_type != ScopeType.ORGANIZATION.value and beneficiary_ids is None:
        raise ValidationError("Name the graduates this campaign goes to.")
    return people if beneficiary_ids is None else people.filter(pk__in=beneficiary_ids)


def _audience_ids(
    caller: Caller, campaign: SurveyCampaign, beneficiary_ids: Collection[uuid.UUID] | None
) -> list[uuid.UUID]:
    # Accounts are closed to other people, so whether each can sign in is read as the system.
    named = None if beneficiary_ids is None else set(beneficiary_ids)
    with caller.elevated():
        found = list(_audience(caller, campaign, named).order_by("pk").values_list("pk", flat=True)[: MAX_AUDIENCE + 1])
    if named is not None and len(found) != len(named):
        raise ValidationError("Some of these graduates cannot be sent this survey. Load the list again.")
    if len(found) > MAX_AUDIENCE:
        raise ValidationError(f"One campaign goes to at most {MAX_AUDIENCE} graduates.")
    return found


def _refuse_chosen_people(campaign: SurveyCampaign, beneficiary_ids: Collection[uuid.UUID] | None) -> None:
    """Whoever picks the group can surround one person with others whose answers they already know."""
    if campaign.is_anonymous and beneficiary_ids is not None:
        raise ConflictError("An anonymous campaign goes to every graduate of the place it belongs to.")


def count_audience(
    user: AppUser, campaign_id: uuid.UUID, beneficiary_ids: Collection[uuid.UUID] | None, *, now: datetime
) -> int:
    with reading(user, now) as caller:
        campaign = find(_visible(caller), campaign_id, _WHAT)
        caller.authorize(Action.SURVEY_MANAGE, Scope.of(campaign))
        _refuse_chosen_people(campaign, beneficiary_ids)
        return len(_audience_ids(caller, campaign, beneficiary_ids))


def _hold_people(beneficiary_ids: list[uuid.UUID]) -> None:
    """A merge or an erasure of any of them waits, and then finds the assignment."""
    before_locking(Step.BENEFICIARY)
    list(
        Beneficiary.objects.select_for_update(no_key=True)
        .filter(pk__in=beneficiary_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def open_campaign(
    user: AppUser,
    campaign_id: uuid.UUID,
    beneficiary_ids: Collection[uuid.UUID] | None,
    *,
    expected: VersionGuard,
    now: datetime,
) -> Campaign:
    with writing(user, now) as caller:
        row, decision = _to_change(caller, campaign_id, expected)
        row.require_draft()
        _refuse_chosen_people(row, beneficiary_ids)
        if row.closes_on < timezone.localdate(now):
            raise ConflictError("The last day has passed. Choose a later one before opening the campaign.")
        version = _version_of(row)
        if version.status != VersionStatus.PUBLISHED.value:
            raise ConflictError("This version of the survey was retired. Choose another before opening the campaign.")
        if row.is_anonymous:
            _require_fit_for_anonymity(row)
        wanted = _audience_ids(caller, row, beneficiary_ids)
        with caller.elevated():
            _hold_people(wanted)
        people = _audience_ids(caller, row, wanted)
        if not people:
            raise ConflictError("Nobody can be sent this survey yet: no graduate here has a portal account.")
        if row.is_anonymous and len(people) < row.min_k_anonymity:
            raise ConflictError(
                f"An anonymous campaign needs at least {row.min_k_anonymity} graduates, and this one reaches fewer."
            )
        row.open(len(people), words_for(definition_of(row), now=now), now)
        with caller.elevated():
            SurveyAssignment.objects.bulk_create(
                [
                    SurveyAssignment(
                        campaign=row,
                        instrument_id=row.instrument_id,
                        template_version=row.template_version,
                        mode=row.mode,
                        beneficiary_id=person,
                        created_at=now,
                        updated_at=now,
                    )
                    for person in people
                ],
                batch_size=500,
            )
        enqueue_outbox_event("survey.campaign.opened", {"campaign_id": str(row.pk)})
        caller.finish(decision, "survey.campaign.open", CAMPAIGN, row.pk, {"eligible_count": row.eligible_count})
        return _view([row])[0]


def _close(row: SurveyCampaign, now: datetime) -> None:
    """With system rights, holding the campaign, so every answer is either in this count or refused."""
    before_locking(Step.DRAFT)
    SurveyDraft.objects.filter(assignment__campaign=row).delete()
    row.close(count_answers(row), now)


def close_campaign(user: AppUser, campaign_id: uuid.UUID, *, expected: VersionGuard, now: datetime) -> Campaign:
    with writing(user, now) as caller:
        row, decision = _to_change(caller, campaign_id, expected)
        with caller.elevated():
            _close(row, now)
        caller.finish(decision, "survey.campaign.close", CAMPAIGN, row.pk, {"submitted_count": row.submitted_count})
        return _view([row])[0]


def close_finished_campaigns(*, now: datetime) -> int:
    """Close every campaign whose last day has passed."""
    today = timezone.localdate(now)
    finished = Q(status=CampaignStatus.OPEN.value, closes_on__lt=today)
    with rls_transaction(SYSTEM_CONTEXT):
        waiting = list(SurveyCampaign.objects.filter(finished).order_by("pk").values_list("pk", flat=True))
    closed = 0
    for campaign_id in waiting:
        with rls_transaction(SYSTEM_CONTEXT):
            row = lock_container(SurveyCampaign.objects.all(), campaign_id, _WHAT)
            if row.status != CampaignStatus.OPEN.value:
                continue
            _close(row, now)
            record_audit_event(
                action="survey.campaign.close",
                resource_type=CAMPAIGN,
                resource_id=str(row.pk),
                outcome="success",
                actor_role="system",
                metadata={"submitted_count": row.submitted_count},
            )
            closed += 1
    return closed
