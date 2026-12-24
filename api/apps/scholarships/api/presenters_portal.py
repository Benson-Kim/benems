"""How the graduate's own pages show an application. Staff, their views and their timing never appear."""

from __future__ import annotations

from django.http import JsonResponse

from apps.identity.api.endpoints import versioned_response
from apps.scholarships.api.schemas import portal as s
from apps.scholarships.domain.enums import ApplicationState, ChecklistStatus
from apps.scholarships.domain.rules import shown_to_graduate
from apps.scholarships.models import ScholarshipApplication
from apps.scholarships.services.queries import PortalApplication


def portal_receipt(app: ScholarshipApplication, status: int = 200) -> JsonResponse:
    receipt = s.PortalScholarshipApplicationReceipt(
        id=app.pk,
        reference_code=app.reference_code,
        state=shown_to_graduate(ApplicationState(app.state)),
        current_revision=app.current_revision,
        version=app.portal_version,
    )
    return versioned_response(receipt, app.portal_version, status)


def portal_application(view: PortalApplication) -> s.PortalScholarshipApplicationResponse:
    app = view.application
    return s.PortalScholarshipApplicationResponse(
        id=app.pk,
        reference_code=app.reference_code,
        graduate_id=app.beneficiary_id,
        cycle_id=app.cycle_id,
        cycle_label=app.cycle.label,
        course_label=app.course_label,
        enrollment_id=app.enrollment_id,
        predecessor_application_id=app.predecessor_application_id,
        state=view.state,
        current_revision=app.current_revision,
        received_on=app.received_on,
        withdrawal_reason=app.withdrawal_reason,
        information_request=view.information_request,
        checklist=[
            s.PortalScholarshipChecklistItem(
                item_key=item.item_key, is_required=item.is_required, status=ChecklistStatus(item.status)
            )
            for item in view.checklist
        ],
        award=s.PortalScholarshipAward.model_validate(view.award) if view.award else None,
        version=app.portal_version,
        created_at=app.created_at,
    )
