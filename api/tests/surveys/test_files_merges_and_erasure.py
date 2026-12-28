"""What becomes of someone's surveys besides answering them: their files, a merge, an erasure and the purge."""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from django.utils import timezone

from apps.beneficiaries.services import merges
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.exports.domain.datasets import Reach, RowScope, Sensitivity, dataset
from apps.exports.models import ExportFormat
from apps.exports.services.rendering import FORMATS, Sheet
from apps.identity.domain.roles import Role, ScopeType
from apps.identity.models import ScopeNode
from apps.platform.domain.errors import ConflictError, ValidationError
from apps.platform.services.durable_store import FileStore
from apps.platform.services.personal_data import ERASED_TEXT, registry
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.retention.services.erasure import decide_erasure, request_erasure, run_erasure
from apps.retention.services.purge import purge_expired
from apps.surveys.adapters import survey_file_scope
from apps.surveys.domain.enums import CampaignMode, CampaignStatus, SurveyAssignmentStatus
from apps.surveys.domain.limits import ANONYMOUS_RESPONSE_DAYS
from apps.surveys.models import (
    SurveyAnonymousResponse,
    SurveyAssignment,
    SurveyCampaign,
    SurveyDocumentLink,
    SurveyDraft,
    SurveyStaffNote,
    SurveySubmission,
)
from apps.surveys.services import submissions
from tests.people import graduate_scope, new_school, staff
from tests.surveys.support import World, choice, definition, files, fresh, new_world, rows, words

pytestmark = [pytest.mark.production_database, pytest.mark.django_db]
PROOF = definition(choice("enrolled"), files("proof"), files("extra"), words("comment"))


@pytest.fixture
def office(production_database: None, one_transaction_for_several: None) -> World:
    """For work done by several people and the system together, whose own row rules have tests elsewhere."""
    return new_world()


def add_file(world: World, assignment: SurveyAssignment, **extra: Any) -> str:
    user, person = world.graduates[0]
    if not rows(ScopeNode, pk=person.pk):
        graduate_scope(person)
    values = {
        "purpose": Purpose.SURVEY_EVIDENCE.value,
        "scope_type": ScopeType.GRADUATE.value,
        "scope_id": person.pk,
        "subject_type": "survey_assignment",
        "subject_id": assignment.pk,
        "file_name": "letter.pdf",
        "kind": "pdf",
        "status": Document.Status.AVAILABLE,
        "output_key": f"clean/{uuid.uuid4().hex}",
        "clean_size": 10,
        "available_at": timezone.now(),
        "created_by": user,
        **extra,
    }
    with rls_transaction(SYSTEM_CONTEXT):
        return str(Document.objects.create(**values).pk)


def test_every_column_about_a_person_is_accounted_for() -> None:
    assert registry.unclassified() == []


# --- Files ------------------------------------------------------------------------------------------


def test_a_file_is_sent_once_and_only_by_whoever_added_it(world: World) -> None:
    first, second = world.opened(PROOF), world.opened(PROOF)
    mine = world.assignment(first)
    good = add_file(world, mine)
    world.send(first, {"enrolled": "yes", "proof": [good]})
    [link] = rows(SurveyDocumentLink)
    assert (str(link.document_id), link.question_id) == (good, "proof")

    with pytest.raises((ConflictError, ValidationError)):
        world.send(second, {"enrolled": "yes", "proof": [good]})
    theirs = world.assignment(second)
    somebody = staff(Role.LEADERSHIP_COORDINATOR)
    for wrong in (
        add_file(world, theirs, created_by=somebody),
        add_file(world, theirs, purpose=Purpose.BENEFICIARY_FILE.value),
        str(uuid.uuid4()),
    ):
        with pytest.raises(ValidationError, match="not there"):
            world.send(second, {"enrolled": "yes", "proof": [wrong]})
    twice = add_file(world, theirs)
    with pytest.raises(ValidationError, match="one question"):
        world.send(second, {"enrolled": "yes", "proof": [twice], "extra": [twice]})
    assert len(rows(SurveySubmission)) == 1


def test_staff_who_cannot_open_a_file_still_see_that_it_was_sent(world: World) -> None:
    campaign = world.opened(PROOF)
    document = add_file(world, world.assignment(campaign))
    world.send(campaign, {"enrolled": "yes", "proof": [document]})
    [sent] = rows(SurveySubmission)
    for reader, name in (
        (world.coordinator, "letter.pdf"),
        (staff(Role.MENTOR_SURVEY_COORDINATOR, world.school), None),
    ):
        [found] = submissions.get_submission(reader, sent.pk, now=world.now).files
        assert (found.question_id, str(found.document_id), found.file_name) == ("proof", document, name)


def test_a_file_is_named_only_to_those_its_own_rules_let_open_it(office: World) -> None:
    """With a role the row rules do not hold back, so that the services alone decide."""
    campaign = office.opened(PROOF)
    document = add_file(office, office.assignment(campaign))
    office.send(campaign, {"enrolled": "yes", "proof": [document]})
    [sent] = rows(SurveySubmission)
    for reader, name in (
        (office.coordinator, "letter.pdf"),
        (staff(Role.MENTOR_SURVEY_COORDINATOR, office.school), None),
    ):
        [found] = submissions.get_submission(reader, sent.pk, now=office.now).files
        assert found.file_name == name


def test_a_file_belongs_to_the_graduate_and_never_to_an_anonymous_survey(world: World) -> None:
    named, unnamed = world.opened(PROOF), world.anonymous()
    scope = survey_file_scope(world.assignment(named).pk)
    assert scope is not None
    assert (scope.scope_type, scope.scope_id) == (ScopeType.GRADUATE, world.graduates[0][1].pk)
    assert survey_file_scope(world.assignment(unnamed).pk) is None
    assert survey_file_scope(uuid.uuid4()) is None


# --- Merges -----------------------------------------------------------------------------------------


def test_a_merge_moves_unanswered_surveys_and_leaves_one_of_each(office: World) -> None:
    (_, source), (_, target) = office.people(2)
    only_source = office.opened(people=1)
    both = office.opened(people=2)
    sent = office.opened(people=2)
    office.save(only_source, {"studying": "yes"})
    office.send(sent, {"studying": "no"})
    with rls_transaction(SYSTEM_CONTEXT):
        type(target).objects.filter(pk=target.pk).update(user=None)
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        source.pk,
        target.pk,
        source_version=fresh(source).version,
        target_version=fresh(target).version,
        reason="Same person",
    )
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), asked.pk)

    def of(campaign: Any, person: Any) -> list[str]:
        return [row.status for row in rows(SurveyAssignment, campaign=campaign, beneficiary=person)]

    assigned, completed, withdrawn = (status.value for status in SurveyAssignmentStatus)
    assert (of(only_source, source), of(only_source, target)) == ([], [assigned])
    assert (of(both, source), of(both, target)) == ([withdrawn], [assigned])
    assert (of(sent, source), of(sent, target)) == ([completed], [withdrawn])
    assert not rows(SurveyDraft)
    assert rows(SurveySubmission, campaign=sent)[0].beneficiary_id == source.pk


# --- Erasure and the purge --------------------------------------------------------------------------


def test_erasing_someone_leaves_none_of_their_words_and_no_way_to_read_them(
    office: World, served_as_probe: Callable[[], None], tmp_path: Path, settings: Any
) -> None:
    settings.RESTORE_CONTROL_DIRECTORY = str(tmp_path / "controls")
    named, waiting, unnamed = office.opened(PROOF), office.opened(), office.anonymous()
    document = add_file(office, office.assignment(named))
    office.send(named, {"enrolled": "yes", "proof": [document], "comment": "Private words"})
    office.save(waiting, {"comment": "Unfinished words"})
    office.send(unnamed, {"studying": "no"})
    [sent] = rows(SurveySubmission)
    note = submissions.add_note(office.coordinator, sent.pk, "Remark on them", now=office.now)
    user, person = office.graduates[0]
    with rls_transaction(SYSTEM_CONTEXT):
        type(user).objects.filter(pk=user.pk).update(is_active=False)

    now = office.now
    served_as_probe()
    asked = request_erasure(staff(Role.RECORDS_STEWARD), "beneficiary", person.pk, "They asked in writing", now=now)
    decided = decide_erasure(staff(Role.SYSTEM_ADMIN), asked.pk, approve=True, now=now)
    assert run_erasure(decided.pk, FileStore(tmp_path / "controls"), now=now).status == "completed"

    stored = fresh(sent)
    assert not rows(SurveyDraft)
    assert stored.structured_answers_json == {}
    with rls_transaction(SYSTEM_CONTEXT):
        assert submissions.unsealed([stored]) == [{"comment": ERASED_TEXT}]
    assert submissions.get_note(office.coordinator, sent.pk, note.pk, now=now).body == ERASED_TEXT
    with pytest.raises(ConflictError, match="erased"):
        submissions.add_note(office.coordinator, sent.pk, "One more", now=now)
    assert len(rows(SurveyStaffNote)) == 1
    assert not rows(SurveyDocumentLink)
    assert len(rows(SurveyAnonymousResponse)) == 1


def test_the_purge_closes_campaigns_and_deletes_what_is_due(office: World) -> None:
    named, unnamed = office.opened(closes_on=office.today + timedelta(days=60)), office.anonymous()
    office.save(named, {"studying": "yes"})
    office.send(unnamed, {"studying": "no"})
    assert purge_expired(now=office.now)["survey_drafts"] == 0

    month = purge_expired(now=office.now + timedelta(days=31))
    assert (month["survey_campaigns_closed"], month["survey_drafts"]) == (1, 1)
    assert month["anonymous_survey_responses"] == 0
    closed = fresh(unnamed)
    assert (closed.status, closed.submitted_count) == (CampaignStatus.CLOSED.value, 1)
    assert len(rows(SurveyAnonymousResponse)) == 1


def test_the_purge_deletes_anonymous_answers_once_their_time_has_ended(
    office: World, served_as_probe: Callable[[], None]
) -> None:
    kept, due = office.anonymous(), office.campaign(mode=CampaignMode.ANONYMOUS)
    office.send(kept, {"studying": "no"})
    last_day = office.today - timedelta(days=ANONYMOUS_RESPONSE_DAYS + 2)
    with rls_transaction(SYSTEM_CONTEXT):
        found = SurveyCampaign.objects.filter(pk=due.pk)
        found.update(closes_on=last_day, version=2)
        found.update(status="open", opens_at=office.now, eligible_count=5, version=3)
        SurveyAnonymousResponse.objects.create(campaign_id=due.pk, bucket_date=last_day)
    served_as_probe()
    done = purge_expired(now=office.now)
    assert (done["survey_campaigns_closed"], done["anonymous_survey_responses"]) == (1, 1)
    assert [row.campaign_id for row in rows(SurveyAnonymousResponse)] == [kept.pk]
    assert fresh(due).submitted_count == 1


# --- Exports ----------------------------------------------------------------------------------------


def test_answers_are_exported_for_the_schools_someone_can_see(world: World) -> None:
    campaign = world.opened(PROOF)
    world.send(campaign, {"enrolled": "yes", "comment": "x"})
    source = dataset("survey_answers")
    assert source is not None
    assert [column.sensitivity for column in source.columns][-1] is Sensitivity.SENSITIVE
    with rls_transaction(SYSTEM_CONTEXT):
        mine = list(source.rows(Reach(False, frozenset({RowScope(ScopeType.SCHOOL, world.school.pk)}))))
        other = list(source.rows(Reach(False, frozenset({RowScope(ScopeType.SCHOOL, new_school().pk)}))))
    assert [row.values[4:] for row in mine] == [("Which enrolled?", "Yes"), ("Tell us about comment", "x")]
    assert not other
    header = tuple(column.label for column in source.columns)
    written = FORMATS[ExportFormat.CSV].write(Sheet("t", "", header, [("=1+1", *row.values[1:]) for row in mine]))
    first = next(iter(list(csv.reader(io.StringIO(written.decode("utf-8-sig"), newline="")))[1:]))
    assert not first[0].startswith("=")
