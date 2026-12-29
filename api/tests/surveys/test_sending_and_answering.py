"""From a draft survey to stored answers, run as the role the server connects with."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.sealed_text import SUBJECT_KIND
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import ScopeNode
from apps.platform.domain.errors import (
    ConflictError,
    DomainError,
    NotFoundError,
    PermissionDeniedError,
    PreconditionFailedError,
    ValidationError,
)
from apps.platform.models import AuditEvent, OutboxMessage
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.subject_keys import SubjectTextSealer
from apps.surveys.domain.enums import CampaignMode, SurveyAssignmentStatus
from apps.surveys.domain.errors import InvalidLogicError
from apps.surveys.models import (
    SurveyAnonymousResponse,
    SurveyAssignment,
    SurveyCampaign,
    SurveyDraft,
    SurveyInstrument,
    SurveyStaffNote,
    SurveySubmission,
)
from apps.surveys.services import campaigns, instruments, portal, question_bank, results, submissions
from apps.surveys.services.context import Scope
from apps.surveys.services.definitions import QUESTION
from tests.people import new_beneficiary, new_school, staff
from tests.surveys.support import (
    CHOICES_ONLY,
    STUDYING,
    World,
    at,
    choice,
    definition,
    files,
    fresh,
    new_world,
    options,
    rows,
    shown_when,
    words,
)

pytestmark = pytest.mark.django_db


# --- Building ---------------------------------------------------------------------------------------


def test_changing_a_published_survey_starts_the_next_version(world: World) -> None:
    first = world.published()
    row = rows(SurveyInstrument, pk=first.instrument_id)[0]
    changed = instruments.save_draft(
        world.coordinator, row.pk, definition(choice("other")), expected=at(row.version), now=world.now
    )
    assert [(v.template_version, v.status) for v in changed.versions] == [(2, "draft"), (1, "published")]
    assert fresh(first).definition == first.definition
    again = instruments.save_draft(world.coordinator, row.pk, STUDYING, expected=at(changed.row.version), now=world.now)
    assert [v.template_version for v in again.versions] == [2, 1]
    back = instruments.discard_draft(world.coordinator, row.pk, expected=at(again.row.version), now=world.now)
    assert [v.template_version for v in back.versions] == [1]


def test_a_stale_save_is_refused(world: World) -> None:
    made = world.template()
    instruments.save_draft(world.coordinator, made.row.pk, STUDYING, expected=at(made.row.version), now=world.now)
    with pytest.raises(PreconditionFailedError):
        instruments.save_draft(world.coordinator, made.row.pk, STUDYING, expected=at(made.row.version), now=world.now)


def test_an_unsound_survey_can_be_saved_but_not_published(world: World) -> None:
    loop = definition(
        choice("one"), choice("two"), rules=[shown_when("one", "two", "yes"), shown_when("two", "one", "yes")]
    )
    made = world.template(loop)
    assert instruments.check_definition(world.coordinator, loop, now=world.now)
    with pytest.raises(InvalidLogicError):
        instruments.publish(world.coordinator, made.row.pk, expected=at(made.row.version), now=world.now)


def test_a_retired_version_starts_no_new_campaign(world: World) -> None:
    version = world.published()
    row = rows(SurveyInstrument, pk=version.instrument_id)[0]
    campaign = world.campaign()
    used = rows(SurveyInstrument, pk=campaign.instrument_id)[0]
    instruments.retire_version(world.coordinator, row.pk, version.pk, expected=at(row.version), now=world.now)
    only = instruments.get_instrument(world.coordinator, used.pk, now=world.now)
    instruments.retire_version(
        world.coordinator, used.pk, only.versions[0].pk, expected=at(used.version), now=world.now
    )
    world.people(1)
    with pytest.raises(ConflictError, match="retired"):
        campaigns.open_campaign(world.coordinator, campaign.pk, None, expected=at(campaign.version), now=world.now)


def test_a_clone_is_a_survey_of_its_own(world: World) -> None:
    source = world.published()
    copy = instruments.clone(
        world.coordinator, source.instrument_id, source.pk, code="copied-one", scope=Scope(), now=world.now
    )
    assert (copy.row.code, copy.versions[0].status) == ("COPIED-ONE", "draft")
    with pytest.raises(ConflictError, match="code"):
        instruments.clone(
            world.coordinator, source.instrument_id, source.pk, code="COPIED-ONE", scope=Scope(), now=world.now
        )


def test_a_new_wording_leaves_the_old_one_in_the_bank(world: World) -> None:
    asked = QUESTION.validate_python(choice("mood", "good", "bad"))
    made = question_bank.create_item(world.coordinator, name="Mood", question=asked, scope=Scope(), now=world.now)
    better = QUESTION.validate_python(choice("mood", "good", "fair", "bad"))
    changed = question_bank.reword_item(
        world.coordinator, made.item.pk, better, expected=at(made.item.version), now=world.now
    )
    found = question_bank.list_versions(world.coordinator, made.item.pk, cursor=None, limit=10, now=world.now)
    assert [version.number for version in found.items] == [2, 1]
    assert found.items[1].pk == made.latest.pk
    with pytest.raises(ConflictError, match="kind"):
        question_bank.reword_item(
            world.coordinator,
            made.item.pk,
            QUESTION.validate_python(words("mood")),
            expected=at(changed.item.version),
            now=world.now,
        )
    from_bank = definition(choice("mood", bank_version_id=str(changed.latest.pk)))
    assert world.template(from_bank)
    with pytest.raises(ValidationError, match="question bank"):
        world.template(definition(choice("mood", bank_version_id="00000000-0000-4000-8000-000000000000")))


def test_school_staff_see_the_organizations_campaigns_and_run_only_their_own(world: World) -> None:
    campaign = world.opened()
    elsewhere = staff(Role.MENTOR_SURVEY_COORDINATOR, new_school())
    assert campaigns.get_campaign(elsewhere, campaign.pk, now=world.now).row.pk == campaign.pk
    with pytest.raises(PermissionDeniedError):
        campaigns.close_campaign(elsewhere, campaign.pk, expected=at(campaign.version), now=world.now)
    with pytest.raises(PermissionDeniedError):
        results.campaign_results(elsewhere, campaign.pk, now=world.now)
    theirs = world.campaign(scope=Scope(ScopeType.SCHOOL, world.school.pk))
    with pytest.raises(NotFoundError):
        campaigns.get_campaign(elsewhere, theirs.pk, now=world.now)
    with pytest.raises(PermissionDeniedError):
        instruments.create_instrument(elsewhere, code="MINE", scope=Scope(), definition=STUDYING, now=world.now)
    seen = campaigns.list_campaigns(elsewhere, status=None, cursor=None, limit=10, now=world.now).items
    assert [one.row.pk for one in seen] == [campaign.pk]


@pytest.mark.usefixtures("production_database", "one_transaction_for_several")
def test_what_one_school_keeps_is_not_used_by_another() -> None:
    """With a role the row rules do not hold back, so that the services alone refuse."""
    world = new_world()
    school = Scope(ScopeType.SCHOOL, world.school.pk)
    asked = QUESTION.validate_python(choice("mood"))
    kept = question_bank.create_item(world.coordinator, name="Mood", question=asked, scope=school, now=world.now)
    content = definition(choice("mood", bank_version_id=str(kept.latest.pk)))
    theirs = instruments.create_instrument(
        world.coordinator, code="THEIRS", scope=school, definition=content, now=world.now
    )
    ready = instruments.publish(world.coordinator, theirs.row.pk, expected=at(theirs.row.version), now=world.now)

    other = new_school()
    elsewhere, own = staff(Role.MENTOR_SURVEY_COORDINATOR, other), Scope(ScopeType.SCHOOL, other.pk)
    with pytest.raises(ValidationError, match="not there"):
        instruments.check_definition(elsewhere, content, now=world.now)
    with pytest.raises(ValidationError, match="not there"):
        instruments.create_instrument(elsewhere, code="MINE", scope=own, definition=content, now=world.now)
    terms = campaigns.Terms("Check-in", CampaignMode.IDENTIFIED, 5, world.today + timedelta(days=7))
    with pytest.raises(ValidationError, match="published version"):
        campaigns.create_campaign(
            elsewhere, instrument_id=ready.row.pk, template_version=1, terms=terms, scope=own, now=world.now
        )
    assert not rows(SurveyCampaign)


# --- Sending ----------------------------------------------------------------------------------------


def test_a_campaign_goes_to_everyone_who_can_answer(world: World) -> None:
    people = world.people(3)
    campaign = world.campaign()
    assert campaigns.count_audience(world.coordinator, campaign.pk, None, now=world.now) == 3
    opened = campaigns.open_campaign(world.coordinator, campaign.pk, None, expected=at(campaign.version), now=world.now)
    sent = rows(SurveyAssignment, campaign=campaign)
    assert opened.row.eligible_count == 3
    assert {row.beneficiary_id for row in sent} == {person.pk for _, person in people}
    with pytest.raises(ConflictError, match="opened"):
        campaigns.update_campaign(
            world.coordinator, campaign.pk, {"title": "Late"}, expected=at(opened.row.version), now=world.now
        )


def test_a_campaign_never_goes_to_the_person_sending_it(world: World) -> None:
    own = new_beneficiary(world.school, "Facilitator Example", user=world.coordinator)
    [(_, other)] = world.people(1)
    campaign = world.campaign()
    assert campaigns.count_audience(world.coordinator, campaign.pk, None, now=world.now) == 1
    with pytest.raises(ValidationError, match="cannot be sent"):
        campaigns.open_campaign(
            world.coordinator, campaign.pk, [own.pk, other.pk], expected=at(campaign.version), now=world.now
        )


@pytest.mark.parametrize(
    ("content", "people", "terms", "why"),
    [
        (None, 4, {}, "at least 5"),
        (None, 6, {"min_k_anonymity": 7}, "at least 7"),
    ],
)
def test_an_anonymous_campaign_opens_only_on_safe_terms(
    world: World, content: object, people: int, terms: dict[str, object], why: str
) -> None:
    with pytest.raises(ConflictError, match=why):
        world.anonymous(content, people=people, **terms)  # type: ignore[arg-type]


def test_nobody_chooses_who_gets_an_anonymous_campaign(world: World) -> None:
    ids = [person.pk for _, person in world.people(6)]
    campaign = world.campaign(definition(choice("mood")), mode=CampaignMode.ANONYMOUS)
    with pytest.raises(ConflictError, match="every graduate"):
        campaigns.count_audience(world.coordinator, campaign.pk, ids, now=world.now)
    with pytest.raises(ConflictError, match="every graduate"):
        campaigns.open_campaign(world.coordinator, campaign.pk, ids, expected=at(campaign.version), now=world.now)
    assert not rows(SurveyAssignment, campaign=campaign)


@pytest.mark.parametrize(
    ("asked", "why"),
    [
        (words("comment"), "“Tell us about comment” asks for an answer in people's own words"),
        ({"kind": "short_text", "id": "town", "label": "Which town?"}, "“Which town\\?” asks for an answer in"),
        (files("proof"), "“Add proof” asks for a file"),
    ],
)
def test_an_anonymous_campaign_never_asks_for_what_shows_who_answered(
    world: World, asked: dict[str, object], why: str
) -> None:
    content = definition(choice("mood"), asked)
    with pytest.raises(ConflictError, match=why):
        world.campaign(content, mode=CampaignMode.ANONYMOUS)
    assert not rows(SurveyCampaign)
    named = world.campaign(content)
    with pytest.raises(ConflictError, match=why):
        campaigns.update_campaign(
            world.coordinator, named.pk, {"mode": CampaignMode.ANONYMOUS}, expected=at(named.version), now=world.now
        )
    assert fresh(named).mode == CampaignMode.IDENTIFIED.value


@pytest.mark.parametrize(
    "asked",
    [
        {
            "kind": "consent_acknowledgment",
            "id": "a",
            "label": "Only one",
            "statement_text": "Yes",
            "policy_version": "1",
        },
        {"kind": "multi_select", "id": "a", "label": "Only one", "options": options("x", "y"), "min_selected": 2},
        {"kind": "numeric", "id": "a", "label": "Only one", "min_value": "1", "max_value": "1"},
        {
            "kind": "date",
            "id": "a",
            "label": "Only one",
            "earliest": {"on": "2026-01-01"},
            "latest": {"on": "2026-01-01"},
        },
    ],
)
def test_an_anonymous_campaign_asks_everybody_what_has_one_answer(world: World, asked: dict[str, object]) -> None:
    optional = definition(asked | {"required": False})
    with pytest.raises(ConflictError, match="“Only one” may be skipped"):
        world.campaign(optional, mode=CampaignMode.ANONYMOUS)
    named = world.campaign(optional)
    with pytest.raises(ConflictError, match="“Only one” may be skipped"):
        campaigns.update_campaign(
            world.coordinator, named.pk, {"mode": CampaignMode.ANONYMOUS}, expected=at(named.version), now=world.now
        )
    assert world.campaign(definition(asked), mode=CampaignMode.ANONYMOUS).is_anonymous


def test_opening_checks_again_that_an_anonymous_survey_shows_nobody(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.people(6)
    campaign = world.campaign(mode=CampaignMode.ANONYMOUS)
    monkeypatch.setattr(campaigns, "definition_of", lambda _: STUDYING)
    with pytest.raises(ConflictError, match="own words"):
        campaigns.open_campaign(world.coordinator, campaign.pk, None, expected=at(campaign.version), now=world.now)
    assert not rows(SurveyAssignment)


def test_an_anonymous_answer_is_never_kept_in_someones_own_words(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    campaign = world.anonymous()
    monkeypatch.setattr(portal, "definition_of", lambda _: STUDYING)
    with pytest.raises(ConflictError, match="own words"):
        world.send(campaign, {"studying": "no", "comment": "I am the one from Kisumu"})
    assert not rows(SurveyAnonymousResponse)
    assert world.assignment(campaign).status == SurveyAssignmentStatus.ASSIGNED.value


def test_an_anonymous_campaign_belongs_to_a_school_or_to_everyone(world: World) -> None:
    with rls_transaction(SYSTEM_CONTEXT):
        event = ScopeNode.register(ScopeType.EVENT, "April visit", parent=None, created_by=None, now=world.now)
    visit = Scope(ScopeType.EVENT, event.pk)
    with pytest.raises(ConflictError, match="must belong to a school"):
        world.campaign(mode=CampaignMode.ANONYMOUS, scope=visit)
    named = world.campaign(CHOICES_ONLY, scope=visit)
    with pytest.raises(ConflictError, match="must belong to a school"):
        campaigns.update_campaign(
            world.coordinator, named.pk, {"mode": CampaignMode.ANONYMOUS}, expected=at(named.version), now=world.now
        )
    school = Scope(ScopeType.SCHOOL, world.school.pk)
    assert world.campaign(mode=CampaignMode.ANONYMOUS, scope=school).is_anonymous


def test_an_anonymous_group_is_never_smaller_than_five(world: World) -> None:
    with pytest.raises(ValidationError, match="from 5"):
        world.campaign(mode=CampaignMode.ANONYMOUS, min_k_anonymity=4)


# --- Answering --------------------------------------------------------------------------------------


def test_a_draft_is_kept_sealed_and_goes_when_the_survey_is_sent(world: World) -> None:
    campaign = world.opened()
    saved = world.save(campaign, {"studying": "yes", "comment": "Quietly hopeful"})
    draft = rows(SurveyDraft, assignment=saved.assignment)[0]
    assert "hopeful" not in draft.sealed_answers
    found = portal.get_own_survey(world.graduates[0][0], saved.assignment.pk, now=world.now)
    assert found.answers == {"studying": "yes", "comment": "Quietly hopeful"}

    world.send(campaign, {"studying": "yes", "course": "arts", "comment": "Quietly hopeful"})
    assert not rows(SurveyDraft, assignment=saved.assignment)
    stored = rows(SurveySubmission, campaign=campaign)[0]
    assert stored.structured_answers_json == {"studying": "yes", "course": "arts"}
    sealed = stored.sealed_text_answers_json["comment"]
    assert "hopeful" not in json.dumps(stored.sealed_text_answers_json)
    assert SubjectTextSealer().unseal_each(SUBJECT_KIND, [(stored.beneficiary_id, sealed)]) == ["Quietly hopeful"]


@pytest.mark.parametrize(
    "answers",
    [
        {"studying": "no", "course": "arts"},
        {"studying": "no", "invented": "yes"},
        {"studying": "yes"},
        {"studying": "yes", "course": "law"},
        {"course": "arts"},
    ],
)
def test_the_server_decides_which_answers_belong(world: World, answers: dict[str, str]) -> None:
    campaign = world.opened()
    with pytest.raises(ValidationError):
        world.send(campaign, answers)
    assert not rows(SurveySubmission, campaign=campaign)
    assert world.assignment(campaign).status == SurveyAssignmentStatus.ASSIGNED.value


def test_a_draft_arriving_after_the_survey_was_sent_changes_nothing(world: World) -> None:
    campaign = world.opened()
    before = world.assignment(campaign).version
    world.send(campaign, {"studying": "no"})
    for version in (before, world.assignment(campaign).version):
        with pytest.raises(ConflictError, match="already sent"):
            world.save(campaign, {"studying": "yes"}, version=version)
        with pytest.raises(ConflictError, match="already sent"):
            world.send(campaign, {"studying": "no"}, version=version)
    assert not rows(SurveyDraft)
    assert len(rows(SurveySubmission, campaign=campaign)) == 1


def test_an_older_page_cannot_overwrite_a_newer_draft(world: World) -> None:
    campaign = world.opened()
    before = world.assignment(campaign).version
    world.save(campaign, {"studying": "yes"})
    with pytest.raises(PreconditionFailedError):
        world.save(campaign, {"studying": "no"}, version=before)


def test_someone_part_way_through_keeps_the_version_they_started(world: World) -> None:
    campaign = world.opened()
    world.save(campaign, {"studying": "yes"})
    row = rows(SurveyInstrument, pk=campaign.instrument_id)[0]
    changed = instruments.save_draft(
        world.coordinator, row.pk, definition(choice("replacement")), expected=at(row.version), now=world.now
    )
    instruments.publish(world.coordinator, row.pk, expected=at(changed.row.version), now=world.now)
    found = portal.get_own_survey(world.graduates[0][0], world.assignment(campaign).pk, now=world.now)
    assert [question.id for question in found.definition.questions] == ["studying", "course", "comment"]
    world.send(campaign, {"studying": "no"})
    assert rows(SurveySubmission, campaign=campaign)[0].template_version == 1


def test_nobody_reaches_anyone_elses_survey(world: World) -> None:
    campaign = world.opened(people=2)
    mine = world.assignment(campaign, 0)
    stranger = world.graduates[1][0]
    own: portal.OwnSurvey | None = None
    with pytest.raises(NotFoundError):
        own = portal.get_own_survey(stranger, mine.pk, now=world.now)
    for write in (portal.save_own_draft, portal.submit_own_survey):
        with pytest.raises(NotFoundError):
            own = write(stranger, mine.pk, {}, expected=at(mine.version), now=world.now)
    assert own is None


def test_no_answer_is_taken_after_the_last_day_or_once_closed(world: World) -> None:
    campaign = world.opened()
    with pytest.raises(DomainError):
        world.send(campaign, {"studying": "no"}, now=world.now + timedelta(days=15))
    world.save(campaign, {"studying": "no"})
    world.closed(campaign)
    assert not rows(SurveyDraft)
    with pytest.raises(ConflictError, match="closed"):
        world.send(campaign, {"studying": "no"})


# --- What staff see ---------------------------------------------------------------------------------


def test_school_staff_read_their_own_graduates_answers_and_remark_on_them(world: World) -> None:
    campaign = world.opened()
    world.send(campaign, {"studying": "no", "comment": "All well"})
    reader = staff(Role.MENTOR_SURVEY_COORDINATOR, world.school)
    outsider = staff(Role.MENTOR_SURVEY_COORDINATOR, new_school())
    row = submissions.list_submissions(reader, campaign.pk, cursor=None, limit=10, now=world.now).items[0]
    assert submissions.get_submission(reader, row.pk, now=world.now).text == {"comment": "All well"}
    note = submissions.add_note(reader, row.pk, "Follow up in May", now=world.now)
    found = submissions.list_notes(reader, row.pk, cursor=None, limit=10, now=world.now)
    assert [(one.pk, one.body) for one in found.items] == [(note.pk, "Follow up in May")]
    assert "Follow up in May" not in rows(SurveyStaffNote)[0].body

    assert not submissions.list_submissions(outsider, campaign.pk, cursor=None, limit=10, now=world.now).items
    graduate = world.graduates[0][0]
    for user in (outsider, graduate):
        with pytest.raises((NotFoundError, PermissionDeniedError)):
            submissions.list_notes(user, row.pk, cursor=None, limit=10, now=world.now)


def test_an_archived_graduates_answers_take_no_new_notes(world: World) -> None:
    world.people(2)
    campaign = world.opened(people=2)
    for index in range(2):
        world.send(campaign, {"studying": "no"}, index)
    archived, duplicate = (rows(SurveySubmission, beneficiary=person)[0] for _, person in world.graduates)
    with rls_transaction(SYSTEM_CONTEXT):
        people = Beneficiary.objects.filter(pk__in=[archived.beneficiary_id, duplicate.beneficiary_id])
        people.update(archived_at=world.now, archive_reason="Left")
        kept = new_beneficiary(world.school, "Kept Example")
        people.filter(pk=duplicate.beneficiary_id).update(merged_into=kept, user=None)
    with pytest.raises(ConflictError, match="archived"):
        submissions.add_note(world.coordinator, archived.pk, "Follow up", now=world.now)
    submissions.add_note(world.coordinator, duplicate.pk, "Follow up", now=world.now)
    assert [note.submission_id for note in rows(SurveyStaffNote)] == [duplicate.pk]
    with rls_transaction(SYSTEM_CONTEXT):
        Beneficiary.objects.filter(pk=kept.pk).update(archived_at=world.now, archive_reason="Left")
    with pytest.raises(ConflictError, match="archived"):
        submissions.add_note(world.coordinator, duplicate.pk, "Follow up", now=world.now)


def test_a_sent_survey_is_recorded_and_announced(world: World) -> None:
    campaign = world.opened()
    world.send(campaign, {"studying": "no"})
    stored = rows(SurveySubmission, campaign=campaign)[0]
    event = rows(AuditEvent, action="survey.submission.recorded")[0]
    assert (event.actor_id, event.resource_id) == (world.graduates[0][0].pk, str(stored.pk))
    assert rows(OutboxMessage, event_type="survey.submission.recorded")
