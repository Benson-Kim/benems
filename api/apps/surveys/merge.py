"""What happens to surveys when a duplicate graduate record is merged into the one that is kept.

A survey not yet answered moves. If the kept record has the same one, only that one stays, and neither does if the
survey was already answered under either record. What was sent never changes, so it stays on the duplicate, whose
record points at the kept one. A draft was sealed for the duplicate and
only its owner may read it, so it is dropped. All of it runs as the system."""

from __future__ import annotations

import uuid

from django.utils import timezone

from apps.beneficiaries.models import Beneficiary
from apps.beneficiaries.services.access import lineage
from apps.documents.services.subjects import move_subject
from apps.surveys.adapters import scope_of_graduate
from apps.surveys.domain.enums import SurveyAssignmentStatus
from apps.surveys.models import SurveyAssignment, SurveyDraft
from apps.surveys.services.context import Step, before_locking
from apps.surveys.services.portal import ASSIGNMENT


def move_open_surveys(source: Beneficiary, target: Beneficiary) -> list[uuid.UUID]:
    now = timezone.now()
    before_locking(Step.ASSIGNMENT)
    both = [source.pk, *lineage(target)]
    rows = list(SurveyAssignment.objects.select_for_update().filter(beneficiary__in=both).order_by("pk"))
    waiting = [row for row in rows if row.status == SurveyAssignmentStatus.ASSIGNED.value]
    leaving = [row for row in waiting if row.beneficiary_id == source.pk]
    before_locking(Step.DRAFT)
    SurveyDraft.objects.filter(assignment__in=leaving).delete()
    sent = {row.campaign_id for row in rows if row.status == SurveyAssignmentStatus.COMPLETED.value}
    for assignment in waiting:
        if assignment not in leaving and assignment.campaign_id in sent:
            SurveyDraft.objects.filter(assignment=assignment).delete()
            assignment.withdraw(now)
    already = {row.campaign_id for row in rows if row not in leaving}
    moved = []
    for assignment in leaving:
        if assignment.campaign_id in already:
            assignment.withdraw(now)
            continue
        assignment.move_to(target, now)
        move_subject(ASSIGNMENT, assignment.pk, scope_of_graduate(target.pk))
        moved.append(assignment.pk)
    return moved
