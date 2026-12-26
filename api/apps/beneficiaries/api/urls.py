from __future__ import annotations

from apps.beneficiaries.api.views import family, majority, merges, records
from apps.identity.api.endpoints import route
from apps.identity.api.routing import Route

_ONE = "beneficiaries/{beneficiary_id}"
_MEMBER = f"{_ONE}/family/{{member_id}}"
_MERGE = "beneficiary-merge-requests"
_CASE = "majority-transitions/{case_id}"

ROUTES: tuple[Route, ...] = (
    route("me/beneficiary", "own-beneficiary", GET=records.get_own_beneficiary),
    route("beneficiaries", "beneficiaries", GET=records.list_beneficiaries, POST=records.create_beneficiary),
    route(_ONE, "beneficiary", GET=records.get_beneficiary, PATCH=records.update_beneficiary),
    route(f"{_ONE}/archive", "beneficiary-archive", POST=records.archive_beneficiary),
    route(f"{_ONE}/restore", "beneficiary-restore", POST=records.restore_beneficiary),
    route(f"{_ONE}/account", "beneficiary-account", POST=records.link_account),
    route(f"{_ONE}/account/unlink", "beneficiary-account-unlink", POST=records.unlink_account),
    route(f"{_ONE}/status", "beneficiary-status", GET=records.list_status_history, POST=records.change_status),
    route(f"{_ONE}/family", "beneficiary-family", GET=family.list_family, POST=family.add_family_member),
    route(_MEMBER, "family-member", PATCH=family.update_family_member),
    route(f"{_MEMBER}/archive", "family-member-archive", POST=family.archive_family_member),
    route(f"{_MEMBER}/restore", "family-member-restore", POST=family.restore_family_member),
    route(f"{_MEMBER}/primary-contact", "family-member-primary", POST=family.make_primary_contact),
    route(f"{_ONE}/notes", "beneficiary-notes", GET=family.list_notes, POST=family.add_note),
    route(f"{_ONE}/notes/{{note_id}}/archive", "beneficiary-note-archive", POST=family.archive_note),
    route(
        f"{_ONE}/merge-requests",
        "merge-requests-of-beneficiary",
        GET=merges.list_merge_requests_of,
        POST=merges.request_merge,
    ),
    route(_MERGE, "merge-requests", GET=merges.list_merge_requests),
    route(f"{_MERGE}/{{request_id}}/approve", "merge-request-approve", POST=merges.approve_merge),
    route(f"{_MERGE}/{{request_id}}/reject", "merge-request-reject", POST=merges.reject_merge),
    route("majority-transitions", "majority-transitions", GET=majority.list_cases),
    route(_CASE, "majority-transition", GET=majority.get_case),
    route(f"{_CASE}/verify", "majority-transition-verify", POST=majority.verify),
    route(f"{_CASE}/invite", "majority-transition-invite", POST=majority.invite),
    route("portal/adult-consent", "portal-adult-consent", GET=majority.get_own_consent, POST=majority.give_consent),
)
