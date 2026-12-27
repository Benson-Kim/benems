"""The whole path with the order of locks checked, each request in a transaction of its own as in production."""

from __future__ import annotations

import uuid

import pytest
from django.utils import timezone

from apps.beneficiaries.services import merges
from apps.documents.domain.purposes import Purpose
from apps.documents.models import Document
from apps.identity.domain.roles import Role, ScopeType
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.surveys.models import SurveyAnonymousResponse, SurveyAssignment, SurveyDocumentLink, SurveySubmission
from apps.surveys.services import submissions
from tests.people import staff
from tests.surveys.support import choice, definition, files, fresh, new_world, rows, words

pytestmark = [pytest.mark.production_database, pytest.mark.django_db(transaction=True)]
PROOF = definition(choice("enrolled"), files("proof"), words("comment"))


def test_every_request_takes_its_locks_in_the_shared_order() -> None:
    world = new_world()
    named, unnamed, later = world.opened(PROOF, people=1), world.anonymous(), world.opened(people=1)
    user, person = world.graduates[0]
    with rls_transaction(SYSTEM_CONTEXT):
        document = Document.objects.create(
            purpose=Purpose.SURVEY_EVIDENCE.value,
            scope_type=ScopeType.GRADUATE.value,
            scope_id=person.pk,
            subject_type="survey_assignment",
            subject_id=world.assignment(named).pk,
            file_name="letter.pdf",
            kind="pdf",
            status=Document.Status.AVAILABLE,
            output_key=f"clean/{uuid.uuid4().hex}",
            clean_size=10,
            available_at=timezone.now(),
            created_by=user,
        )
    world.save(named, {"enrolled": "yes", "comment": "Part way"})
    world.send(named, {"enrolled": "yes", "proof": [str(document.pk)], "comment": "Done"})
    world.save(unnamed, {"studying": "no"})
    world.send(unnamed, {"studying": "no"})
    world.save(later, {"studying": "yes"})
    submissions.add_note(world.coordinator, rows(SurveySubmission)[0].pk, "Follow up", now=world.now)
    assert len(rows(SurveyDocumentLink)) == len(rows(SurveyAnonymousResponse)) == 1

    _, kept = world.graduates[1]
    with rls_transaction(SYSTEM_CONTEXT):
        type(kept).objects.filter(pk=kept.pk).update(user=None)
    asked = merges.request_merge(
        staff(Role.RECORDS_STEWARD),
        person.pk,
        kept.pk,
        source_version=fresh(person).version,
        target_version=fresh(kept).version,
        reason="Same person",
    )
    merges.approve_merge(staff(Role.SYSTEM_ADMIN), asked.pk)
    assert rows(SurveyAssignment, campaign=later)[0].beneficiary_id == kept.pk
    assert world.closed(unnamed).submitted_count == 1
