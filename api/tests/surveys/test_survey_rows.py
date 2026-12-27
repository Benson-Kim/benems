"""What the database itself refuses, whoever asks: through the services' role, and with system rights."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import timedelta
from functools import partial
from importlib import import_module
from typing import Any

import pytest
from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.db.models import F

from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.education.domain.instruments import INSTRUMENTS
from apps.identity.domain.policy import RULES, Action
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import AppUser, ScopeNode
from apps.platform.db.append_only import RETENTION_PURGE_SETTING
from apps.platform.domain.errors import NotFoundError, PermissionDeniedError
from apps.platform.services.rls import SYSTEM_CONTEXT, ActorContext, rls_transaction
from apps.surveys.domain.enums import CampaignMode
from apps.surveys.domain.limits import ANONYMOUS_RESPONSE_DAYS
from apps.surveys.domain.soundness import problems_of
from apps.surveys.models import (
    QuestionBankItem,
    QuestionBankItemVersion,
    SurveyAnonymousResponse,
    SurveyAssignment,
    SurveyCampaign,
    SurveyDocumentLink,
    SurveyDraft,
    SurveyInstrument,
    SurveyInstrumentVersion,
    SurveyStaffNote,
    SurveySubmission,
)
from apps.surveys.services import campaigns, instruments, question_bank, results, submissions
from apps.surveys.services.context import Scope
from apps.surveys.services.definitions import DEFINITION, QUESTION
from tests.conftest import context_of, grant
from tests.people import new_account, new_school, staff
from tests.surveys.support import World, at, choice, definition, files, rows, words

pytestmark = [pytest.mark.production_database, pytest.mark.django_db]
rules = import_module("apps.surveys.migrations.0002_survey_rules")


class _Undo(Exception):
    pass


def sqlstate(change: Callable[[], object], ctx: ActorContext = SYSTEM_CONTEXT, *, purging: bool = False) -> str:
    """What the database answers. A change it lets through is undone."""
    try:
        with transaction.atomic(), rls_transaction(ctx):
            with connection.cursor() as cursor:
                if purging:
                    cursor.execute("SELECT set_config(%s, 'on', true)", [RETENTION_PURGE_SETTING])
                change()
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            raise _Undo
    except _Undo:
        return ""
    except DatabaseError as error:
        return str(getattr(error.__cause__, "sqlstate", "")) or "unknown"


def test_the_row_rules_name_the_roles_the_policy_names() -> None:
    def named(action: Action) -> list[str]:
        return sorted(role.value for role in RULES[action].roles)

    assert sorted(rules.VIEW) == named(Action.SURVEY_VIEW)
    assert sorted(rules.MANAGE) == named(Action.SURVEY_MANAGE)
    assert sorted(rules.PORTAL) == named(Action.PORTAL_SURVEY_SUBMIT)
    assert rules.ANONYMOUS_DAYS == ANONYMOUS_RESPONSE_DAYS


@pytest.mark.usefixtures("db")
def test_the_first_surveys_are_the_ones_already_in_use() -> None:
    seeds = import_module("apps.surveys.migrations.0003_first_instruments")
    with rls_transaction(SYSTEM_CONTEXT), connection.schema_editor() as editor:
        seeds.reverse(apps, editor)
        assert not SurveyInstrument.objects.filter(code__in=[known.id for known in INSTRUMENTS]).exists()
        seeds.forward(apps, editor)
    for known in INSTRUMENTS:
        [row] = rows(SurveyInstrument, code=known.id)
        [version] = rows(SurveyInstrumentVersion, instrument=row, template_version=known.version)
        content = DEFINITION.validate_python(version.definition)
        assert (version.status, version.title) == ("published", known.title)
        assert [(q.id, q.label) for q in content.questions] == [(q.id, q.text) for q in known.questions]
        assert version.question_count == len(known.questions)
        assert not problems_of(content)


def test_a_published_version_never_changes(world: World) -> None:
    version = world.published()
    found = SurveyInstrumentVersion.objects.filter(pk=version.pk)
    owner = context_of(world.coordinator)
    for ctx in (SYSTEM_CONTEXT, owner):
        assert sqlstate(lambda: found.update(definition={}), ctx) == "42501"
        assert sqlstate(lambda: found.update(title="Another"), ctx) == "42501"
        assert sqlstate(lambda: found.update(question_count=9), ctx) == "42501"
        assert sqlstate(lambda: found.update(status="draft", published_at=None), ctx) == "42501"
        assert sqlstate(lambda: found.delete(), ctx) == "42501"
    retiring = {"status": "retired", "retired_at": world.now, "retired_by": world.coordinator}
    assert sqlstate(lambda: found.update(**retiring), owner) == ""


def test_a_question_bank_wording_is_only_ever_added(world: World) -> None:
    asked = QUESTION.validate_python(choice("mood"))
    made = question_bank.create_item(world.coordinator, name="Mood", question=asked, scope=Scope(), now=world.now)
    found = QuestionBankItemVersion.objects.filter(pk=made.latest.pk)
    with rls_transaction(context_of(world.coordinator)):
        assert found.update(question={}) == 0
        assert found.delete()[0] == 0
    assert rows(QuestionBankItemVersion, pk=made.latest.pk)[0].question == made.latest.question


def test_an_open_campaign_keeps_its_terms(world: World) -> None:
    found = SurveyCampaign.objects.filter(pk=world.anonymous(people=6).pk)
    changes: list[dict[str, Any]] = [
        {"min_k_anonymity": 5, "title": "Other"},
        {"closes_on": F("closes_on") + timedelta(days=1)},
        {"mode": "identified"},
        {"eligible_count": 2},
        {"status": "draft"},
    ]
    for change in changes:
        assert sqlstate(partial(found.update, version=F("version") + 1, **change)) in ("42501", "23514"), change
    assert sqlstate(lambda: found._raw_delete("default")) == "42501"


def test_an_anonymous_campaign_cannot_open_for_a_few_people(world: World) -> None:
    campaign = world.campaign(mode=CampaignMode.ANONYMOUS)
    found = SurveyCampaign.objects.filter(pk=campaign.pk)
    opening = {"status": "open", "opens_at": world.now, "version": campaign.version + 1}
    assert sqlstate(lambda: found.update(eligible_count=4, **opening)) == "23514"
    assert sqlstate(lambda: found.update(min_k_anonymity=4, version=campaign.version + 1)) == "23514"
    assert sqlstate(lambda: found.update(eligible_count=5, **opening)) == ""


def test_an_anonymous_campaign_never_holds_a_survey_that_shows_who_answered(world: World) -> None:
    for asked in (words("comment"), {"kind": "short_text", "id": "town", "label": "Which town?"}, files("proof")):
        campaign = world.campaign(definition(choice("mood"), asked))
        found = SurveyCampaign.objects.filter(pk=campaign.pk)
        assert sqlstate(lambda found=found: found.update(mode="anonymous", version=F("version") + 1)) == "42501"
    with rls_transaction(SYSTEM_CONTEXT):
        [named] = SurveyCampaign.objects.filter(pk=campaign.pk).values()
    again = {**named, "id": uuid.uuid4(), "mode": "anonymous"}
    assert sqlstate(lambda: SurveyCampaign.objects.create(**again)) == "42501"


def test_an_anonymous_assignment_can_never_say_when(world: World) -> None:
    campaign = world.anonymous()
    found = SurveyAssignment.objects.filter(pk=world.assignment(campaign).pk)
    sent = {"status": "completed", "version": F("version") + 1}
    assert sqlstate(lambda: found.update(completed_on=world.today, **sent)) == "23514"
    assert sqlstate(lambda: found.update(updated_at=world.now + timedelta(hours=1), **sent)) == "23514"
    assert sqlstate(lambda: found.update(**sent)) == ""


def _anonymous_row(campaign: SurveyCampaign, **extra: object) -> SurveyAnonymousResponse:
    values = {"campaign": campaign, "bucket_date": campaign.closes_on, "structured_answers_json": {}, **extra}
    return SurveyAnonymousResponse.objects.create(**values)


def test_an_anonymous_answer_is_dated_by_its_campaign_and_taken_while_it_is_open(world: World) -> None:
    campaign = world.anonymous()
    assert sqlstate(lambda: _anonymous_row(campaign)) == ""
    assert sqlstate(lambda: _anonymous_row(campaign, bucket_date=world.today)) == "23503"
    named = world.opened()
    assert sqlstate(lambda: _anonymous_row(named)) == "23503"
    closed = world.closed(campaign)
    assert sqlstate(lambda: _anonymous_row(closed)) == "42501"


def test_anonymous_answers_end_only_in_the_purge_and_only_when_due(world: World) -> None:
    """The answers are written with a last day already past, which only a test can do."""
    long_ago = world.today - timedelta(days=ANONYMOUS_RESPONSE_DAYS + 2)
    made = {}
    for name, last_day in (("due", long_ago), ("kept", world.today + timedelta(days=3))):
        campaign = world.campaign(mode=CampaignMode.ANONYMOUS)
        with rls_transaction(SYSTEM_CONTEXT):
            SurveyCampaign.objects.filter(pk=campaign.pk).update(closes_on=last_day, version=2)
            SurveyCampaign.objects.filter(pk=campaign.pk).update(
                status="open", opens_at=world.now, eligible_count=5, version=3
            )
            made[name] = _anonymous_row(SurveyCampaign.objects.get(pk=campaign.pk))
    due = SurveyAnonymousResponse.objects.filter(pk=made["due"].pk)
    kept = SurveyAnonymousResponse.objects.filter(pk=made["kept"].pk)
    assert sqlstate(lambda: due._raw_delete("default")) == "42501"
    assert sqlstate(lambda: kept._raw_delete("default"), purging=True) == "42501"
    assert sqlstate(lambda: due._raw_delete("default"), purging=True) == ""
    # Even the server's own work has no rule that lets it change one.
    with rls_transaction(SYSTEM_CONTEXT):
        assert due.update(structured_answers_json={"mood": "good"}) == 0
    for ctx in (context_of(world.coordinator), context_of(world.people(1)[0][0])):
        with rls_transaction(ctx):
            assert not SurveyAnonymousResponse.objects.exists()

    with connection.cursor() as cursor:
        cursor.execute("RESET ROLE")
    assert sqlstate(lambda: due.update(structured_answers_json={"mood": "good"}), purging=True) == "42501"

    def empty() -> None:
        with connection.cursor() as cursor:
            cursor.execute("ALTER TABLE surveys_surveyanonymousresponse ENABLE TRIGGER USER")
            cursor.execute("TRUNCATE surveys_surveyanonymousresponse")

    assert sqlstate(empty, purging=True) == "42501"


def test_answers_never_change_and_nobody_writes_them_directly(world: World) -> None:
    campaign = world.opened()
    world.send(campaign, {"studying": "no", "comment": "All well"})
    [stored] = rows(SurveySubmission, campaign=campaign)
    found = SurveySubmission.objects.filter(pk=stored.pk)
    assert sqlstate(lambda: found.update(structured_answers_json={"studying": "yes"})) == "42501"
    assert sqlstate(lambda: found.update(sealed_text_answers_json={})) == "42501"
    assert sqlstate(lambda: found._raw_delete("default")) == "42501"
    assert sqlstate(lambda: found.update(structured_answers_json={})) == ""
    for user in (world.graduates[0][0], world.coordinator):
        with rls_transaction(context_of(user)):
            assert found.update(structured_answers_json={}) == 0
        assert sqlstate(
            lambda: SurveyAssignment.objects.create(
                campaign=campaign,
                instrument_id=campaign.instrument_id,
                template_version=campaign.template_version,
                mode=campaign.mode,
                beneficiary=world.people(2)[1][1],
            ),
            context_of(user),
        )


def test_a_draft_is_its_owners_alone_and_a_remark_never_theirs(world: World) -> None:
    campaign = world.opened(people=2)
    world.save(campaign, {"studying": "yes"}, 0)
    world.send(campaign, {"studying": "no"}, 1)
    [sent] = rows(SurveySubmission, campaign=campaign)
    submissions.add_note(world.coordinator, sent.pk, "Call them", now=world.now)
    writer, sender = world.graduates[0][0], world.graduates[1][0]
    seen = {}
    everyone = {
        "writer": writer,
        "sender": sender,
        "coordinator": world.coordinator,
        "admin": staff(Role.SYSTEM_ADMIN),
        "school": staff(Role.MENTOR_SURVEY_COORDINATOR, world.school),
        "elsewhere": staff(Role.MENTOR_SURVEY_COORDINATOR, new_school()),
    }
    for name, user in everyone.items():
        with rls_transaction(context_of(user)):
            seen[name] = (
                SurveyDraft.objects.count(),
                SurveyStaffNote.objects.count(),
                SurveySubmission.objects.count(),
            )
    assert seen == {
        "writer": (1, 0, 0),
        "sender": (0, 0, 1),
        "coordinator": (0, 1, 1),
        "admin": (0, 1, 1),
        "school": (0, 1, 1),
        "elsewhere": (0, 0, 0),
    }


def test_without_a_chosen_grant_nothing_is_shown(world: World) -> None:
    world.save(world.opened(), {"studying": "yes"})
    nobody = ActorContext(actor_id=world.coordinator.pk, role="", scope_kind="", scope_ref="")
    with rls_transaction(nobody):
        for model in (SurveyInstrument, SurveyCampaign, SurveyAssignment, SurveyDraft, SurveySubmission):
            assert not model._default_manager.exists(), model


def test_staff_cannot_tell_who_answered_an_anonymous_survey(world: World) -> None:
    campaign = world.anonymous()
    with rls_transaction(context_of(world.coordinator)):
        assert not SurveyAssignment.objects.filter(campaign=campaign).exists()


def test_one_file_never_answers_two_surveys(world: World) -> None:
    proof = definition({"kind": "evidence_reference", "id": "proof", "label": "Add proof", "required": False})
    first, second = world.opened(proof), world.opened(proof)
    world.send(first, {})
    world.send(second, {})
    [one], [two] = rows(SurveySubmission, campaign=first), rows(SurveySubmission, campaign=second)
    with rls_transaction(SYSTEM_CONTEXT):
        document = Document.objects.create(
            purpose=Purpose.SURVEY_EVIDENCE.value,
            scope_type=ScopeType.GRADUATE.value,
            scope_id=world.graduates[0][1].pk,
            file_name="proof.pdf",
            created_by=world.graduates[0][0],
            subject_type="survey_assignment",
            subject_id=uuid.uuid4(),
        )
        SurveyDocumentLink.objects.create(submission=one, question_id="proof", document=document)
    again = {"submission": two, "question_id": "proof", "document": document}
    assert sqlstate(lambda: SurveyDocumentLink.objects.create(**again)) == "23505"


def test_an_organizations_campaign_shows_even_when_its_survey_belongs_to_another_school(world: World) -> None:
    home = Scope(ScopeType.SCHOOL, world.school.pk)
    content = definition(choice("mood"))
    made = instruments.create_instrument(
        world.coordinator, code="ONE-SCHOOL", scope=home, definition=content, now=world.now
    )
    instruments.publish(world.coordinator, made.row.pk, expected=at(made.row.version), now=world.now)
    terms = campaigns.Terms("Everyone", CampaignMode.IDENTIFIED, 5, world.today)
    created = campaigns.create_campaign(
        world.coordinator, instrument_id=made.row.pk, template_version=1, terms=terms, scope=Scope(), now=world.now
    )
    elsewhere = staff(Role.MENTOR_SURVEY_COORDINATOR, new_school())
    with rls_transaction(context_of(elsewhere)):
        assert not SurveyInstrument.objects.filter(pk=made.row.pk).exists()
    listed = campaigns.list_campaigns(elsewhere, status=None, cursor=None, limit=10, now=world.now).items
    opened = campaigns.get_campaign(elsewhere, created.row.pk, now=world.now)
    assert [(one.row.pk, one.instrument_code) for one in [*listed, opened]] == [(created.row.pk, "ONE-SCHOOL")] * 2


def test_a_list_read_while_a_question_is_reworded_still_has_its_wording(world: World) -> None:
    asked = QUESTION.validate_python(choice("mood"))
    made = question_bank.create_item(world.coordinator, name="Mood", question=asked, scope=Scope(), now=world.now)
    [read_before] = rows(QuestionBankItem, pk=made.item.pk)
    question_bank.reword_item(world.coordinator, made.item.pk, asked, expected=at(made.item.version), now=world.now)
    with rls_transaction(context_of(world.coordinator)):
        [found] = question_bank._with_latest([read_before])
        assert question_bank._with_latest([]) == []
    assert found.latest.number == 1


def test_files_count_as_an_answer_in_the_results(world: World) -> None:
    proof = definition({"kind": "evidence_reference", "id": "proof", "label": "Add proof", "required": False})
    campaign = world.opened(proof, people=2, min_k_anonymity=1)
    world.send(campaign, {}, 0)
    world.send(campaign, {}, 1)
    sent = rows(SurveySubmission, campaign=campaign)[0]
    with rls_transaction(SYSTEM_CONTEXT):
        document = Document.objects.create(
            purpose=Purpose.SURVEY_EVIDENCE.value,
            scope_type=ScopeType.GRADUATE.value,
            scope_id=sent.beneficiary_id,
            file_name="proof.pdf",
            created_by=world.graduates[0][0],
            subject_type="survey_assignment",
            subject_id=uuid.uuid4(),
        )
        SurveyDocumentLink.objects.create(submission=sent, question_id="proof", document=document)
    [question] = results.campaign_results(world.coordinator, campaign.pk, now=world.now).questions
    assert question.answered == 1


@pytest.mark.parametrize("with_retreats", [True, False])
def test_whoever_may_run_surveys_for_a_retreat_also_finds_them(world: World, with_retreats: bool) -> None:
    def scope(kind: ScopeType, name: str, parent: ScopeNode | None = None) -> ScopeNode:
        return ScopeNode.register(kind, name, parent=parent, created_by=None, now=world.now)

    with rls_transaction(SYSTEM_CONTEXT):
        event, another = scope(ScopeType.EVENT, "Easter trip"), scope(ScopeType.EVENT, "Summer trip")
        own = Scope(ScopeType.RETREAT_DAY, scope(ScopeType.RETREAT_DAY, "First day", event).pk)
        foreign = Scope(ScopeType.RETREAT_DAY, scope(ScopeType.RETREAT_DAY, "Other day", another).pk)
    runner = new_account("Trip runner")
    grant(
        runner,
        Role.LEADERSHIP_COORDINATOR,
        ScopeType.EVENT,
        scope_id=event.pk,
        scope_ref=event.name,
        include_descendants=with_retreats,
    )

    def create(by: AppUser, code: str, place: Scope) -> uuid.UUID:
        content = definition(choice("mood"))
        return instruments.create_instrument(by, code=code, scope=place, definition=content, now=world.now).row.pk

    elsewhere = create(world.coordinator, "ELSEWHERE", foreign)
    with pytest.raises(PermissionDeniedError):
        create(runner, "REFUSED", foreign)
    with pytest.raises(NotFoundError):
        instruments.get_instrument(runner, elsewhere, now=world.now)
    if with_retreats:
        made = create(runner, "OWN-RETREAT", own)
        assert instruments.get_instrument(runner, made, now=world.now).row.pk == made
        listed = instruments.list_instruments(runner, cursor=None, limit=50, now=world.now).items
        assert "OWN-RETREAT" in {one.row.code for one in listed}
    else:
        with pytest.raises(PermissionDeniedError):
            create(runner, "REFUSED", own)
        made = create(world.coordinator, "OWN-RETREAT", own)
        with pytest.raises(NotFoundError):
            instruments.get_instrument(runner, made, now=world.now)
