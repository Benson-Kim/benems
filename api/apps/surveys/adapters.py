"""Where files added to a survey belong."""

from __future__ import annotations

import uuid

from apps.documents.services.subjects import SubjectScope
from apps.identity.domain.roles import ScopeType
from apps.platform.services.rls import SYSTEM_CONTEXT, rls_transaction
from apps.surveys.domain.enums import CampaignMode, SurveyAssignmentStatus
from apps.surveys.models import SurveyAssignment


def scope_of_graduate(beneficiary_id: uuid.UUID) -> SubjectScope:
    """A graduate's scope has the id of their beneficiary record."""
    return SubjectScope(ScopeType.GRADUATE, beneficiary_id)


def survey_file_scope(assignment_id: uuid.UUID) -> SubjectScope | None:
    """The graduate's own scope, so only they and staff of the whole organization can open what they add. An
    anonymous survey takes no files."""
    with rls_transaction(SYSTEM_CONTEXT):
        beneficiary_id = (
            SurveyAssignment.objects.filter(pk=assignment_id, mode=CampaignMode.IDENTIFIED.value)
            .exclude(status=SurveyAssignmentStatus.WITHDRAWN.value)
            .values_list("beneficiary_id", flat=True)
            .first()
        )
    return scope_of_graduate(beneficiary_id) if beneficiary_id is not None else None
