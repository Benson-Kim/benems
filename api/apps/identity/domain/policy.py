"""Server-side authorization: role (RBAC), attributes (ABAC) and scope or ownership (ReBAC).

Pure Python with an injected clock, so every decision is reproducible in tests. The UI's
ui/src/lib/permissions.ts mirrors these rules for presentation only; this module is the authority.
Differences from the UI on purpose: a System Admin has no implicit safeguarding access, and an
action with no stated scope requires an organization-wide grant.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from apps.identity.domain.roles import (
    EXTENDABLE_SCOPES,
    EXTERNAL_ROLES,
    ORGANIZATION_SCOPE_FORBIDDEN_ROLES,
    SAFEGUARDING_CLEARED_ROLES,
    TIER_RANK,
    Role,
    ScopeType,
    SensitivityTier,
)
from apps.platform.domain.errors import PermissionDeniedError
from apps.platform.domain.text import fold_label


class Action(StrEnum):
    BENEFICIARY_EDIT = "beneficiary.edit"
    BENEFICIARY_DELETE = "beneficiary.delete"
    BENEFICIARY_CONTACT = "beneficiary.contact"
    BENEFICIARY_SUPPORT_CASE = "beneficiary.supportCase"
    BENEFICIARY_NOTE = "beneficiary.note"
    EDUCATION_RECORD = "education.record"
    EVENT_VIEW = "event.view"
    EVENT_EDIT = "event.edit"
    EVENT_DELETE = "event.delete"
    TEAM_MANAGE = "team.manage"
    TEAM_VIEW = "team.view"
    TEAM_DELETE = "team.delete"
    SETTINGS_RESET = "settings.reset"
    PORTAL_PREVIEW = "portal.preview"
    MISSION_EDIT_PLANNED_COUNT = "mission.editPlannedCount"
    MISSION_RECORD_ATTENDANCE = "mission.recordAttendance"
    MISSION_APPROVE_PLAN = "mission.approvePlan"
    MISSION_APPROVE_SAFEGUARDING = "mission.approveSafeguarding"
    MISSION_EXPORT_PACK = "mission.exportPack"
    ALLOCATION_APPROVE = "allocation.approve"
    ALLOCATION_WITHDRAW_APPROVAL = "allocation.withdrawApproval"
    ALLOCATION_ARCHIVE = "allocation.archive"
    ALLOCATION_DELETE = "allocation.delete"
    ALLOCATION_EDIT = "allocation.edit"
    ALLOCATION_DISBURSE = "allocation.disburse"
    BUDGET_EDIT = "budget.edit"
    BUDGET_DELETE = "budget.delete"
    FINANCE_VIEW = "finance.view"
    FINANCE_POOL_VIEW = "finance.pool.view"
    FINANCE_POOL_MANAGE = "finance.pool.manage"
    FINANCE_POOL_WITHDRAW_REQUEST = "finance.pool.withdrawRequest"
    FINANCE_POOL_WITHDRAW_APPROVE = "finance.pool.withdrawApprove"
    # Committee budgets. The office someone holds on the committee decides the rest.
    FINANCE_BUDGET_VIEW = "finance.budget.view"
    FINANCE_BUDGET_KEEP = "finance.budget.keep"
    FINANCE_BUDGET_APPROVE = "finance.budget.approve"
    FINANCE_LEDGER_VIEW = "finance.ledger.view"
    FINANCE_LEDGER_KEEP = "finance.ledger.keep"
    FINANCE_LEDGER_APPROVE = "finance.ledger.approve"
    EXPORT_REQUEST = "export.request"
    SCHOLARSHIP_VIEW = "scholarship.view"
    SCHOLARSHIP_MANAGE = "scholarship.manage"
    SCHOLARSHIP_RECOMMEND = "scholarship.recommend"
    SCHOLARSHIP_DECIDE = "scholarship.decide"
    SCHOLARSHIP_RECONSIDER = "scholarship.reconsider"
    PORTAL_SCHOLARSHIP_WRITE = "portal.scholarshipWrite"
    ACCESS_VIEW = "access.view"
    ACCESS_INVITE = "access.invite"
    ACCESS_GRANT = "access.grant"
    ACCESS_GRANT_PRIVILEGED = "access.grantPrivileged"
    ACCESS_REVOKE = "access.revoke"
    USER_DISABLE = "user.disable"
    MFA_RECOVERY_REQUEST = "mfaRecovery.request"
    MFA_RECOVERY_DECIDE = "mfaRecovery.decide"
    ACCESS_REQUEST_DECIDE = "access.decideRequest"
    ACCESS_SCOPE_MANAGE = "access.manageScopes"
    # Releasing data (server only).
    EXPORT_APPROVE = "export.approve"
    PUBLICATION_PREPARE = "publication.prepare"
    PUBLICATION_PUBLISH = "publication.publish"
    # Imports, erasure and closed accounts (server only).
    IMPORT_MANAGE = "import.manage"
    IMPORT_COMMIT = "import.commit"
    ERASURE_REQUEST = "erasure.request"
    ERASURE_DECIDE = "erasure.decide"
    LEGAL_HOLD_MANAGE = "legalHold.manage"
    ACCOUNT_RELEASE = "account.release"
    # Schools, beneficiaries, education and messaging.
    SCHOOL_VIEW = "school.view"
    SCHOOL_MANAGE = "school.manage"
    BENEFICIARY_VIEW = "beneficiary.view"
    BENEFICIARY_VIEW_FAMILY = "beneficiary.viewFamily"
    BENEFICIARY_LINK_ACCOUNT = "beneficiary.linkAccount"
    BENEFICIARY_DECIDE_MERGE = "beneficiary.decideMerge"
    EDUCATION_VIEW = "education.view"
    SURVEY_VIEW = "survey.view"
    SURVEY_MANAGE = "survey.manage"
    SURVEY_EVIDENCE = "survey.evidence"
    TRANSCRIPT_VIEW = "transcript.view"
    TRANSCRIPT_REVIEW = "transcript.review"
    THREAD_VIEW = "thread.view"
    PORTAL_SURVEY_SUBMIT = "portal.survey.submit"
    PORTAL_TRANSCRIPT_UPLOAD = "portal.transcript.upload"
    PORTAL_MESSAGE_MANAGE = "portal.message.manage"
    # Appointing people to safeguarding work.
    SAFEGUARDING_PROPOSE = "safeguarding.propose"
    SAFEGUARDING_APPROVE = "safeguarding.approve"
    # Committees. The office someone holds decides the rest.
    WORKSPACE_VIEW = "workspace.view"
    WORKSPACE_CREATE = "workspace.create"
    WORKSPACE_APPOINT = "workspace.appoint"
    WORKSPACE_TAKE_PART = "workspace.takePart"
    WORKSPACE_VIEW_PINNED = "workspace.viewPinned"
    COLLABORATION_VIEW = "collaboration.view"
    COLLABORATION_MANAGE = "collaboration.manage"
    COORDINATION_VIEW = "coordination.view"
    COORDINATION_PLAN = "coordination.plan"
    # Beneficiaries who turn eighteen.
    MAJORITY_VIEW = "majority.view"
    MAJORITY_VERIFY = "majority.verify"
    MAJORITY_INVITE = "majority.invite"
    PORTAL_ADULT_CONSENT = "portal.adultConsent"
    # Donors, what they fund and what they are shown.
    DONOR_VIEW = "donor.view"
    DONOR_MANAGE = "donor.manage"
    DONOR_REPORT_OPEN = "donor.openReport"
    DONOR_FIGURES_PREPARE = "donor.prepareFigures"
    DONOR_FIGURES_PUBLISH = "donor.publishFigures"
    DONOR_PORTAL_VIEW = "donor.viewPortal"
    SPONSORSHIP_POLICY_VIEW = "sponsorship.viewPolicy"
    SPONSORSHIP_POLICY_PROPOSE = "sponsorship.proposePolicy"
    SPONSORSHIP_POLICY_APPROVE = "sponsorship.approvePolicy"
    SPONSORSHIP_CARD_PREPARE = "sponsorship.prepareCard"
    SPONSORSHIP_CARD_APPROVE = "sponsorship.approveCard"
    PORTAL_SPONSORSHIP_CONSENT = "portal.sponsorshipConsent"
    # Encrypted chat. Which rooms someone reaches depends on who let them in.
    CHAT_USE = "chat.use"
    CHAT_ROOM_OPEN = "chat.openRoom"
    CHAT_SAFEGUARD = "chat.safeguard"
    # Calls belong to conversations. Who may be in one is the conversation's rule.
    CALL_START = "call.start"
    CALL_RECORD = "call.record"


@dataclass(frozen=True, slots=True)
class Rule:
    policy_id: str
    roles: frozenset[Role]
    refusal: str


def _rule(policy_id: str, refusal: str, *roles: Role) -> Rule:
    return Rule(policy_id=policy_id, roles=frozenset(roles), refusal=refusal)


R = Role
_ACCESS_ADMINS = (R.SYSTEM_ADMIN, R.ACCESS_ADMINISTRATOR)
# Fund pools belong to the whole organization, so event staff neither see them nor pay from them.
_FUND_KEEPERS = (R.SYSTEM_ADMIN, R.LEADERSHIP_COORDINATOR)
_PROGRAMME_STAFF = (
    R.SYSTEM_ADMIN,
    R.LEADERSHIP_COORDINATOR,
    R.RECORDS_STEWARD,
    R.SCHOLARSHIP_COORDINATOR,
    R.SCHOLARSHIP_REVIEWER,
    R.SCHOLARSHIP_APPROVER,
    R.MENTOR_SURVEY_COORDINATOR,
    R.SAFEGUARDING_FOCAL_POINT,
)
# Roles whose holders may also be graduates with a portal of their own; ownership is checked separately.
_SELF_SERVICE = (
    R.GRADUATE,
    R.GRADUATE_FACILITATOR,
    R.SYSTEM_ADMIN,
    R.LEADERSHIP_COORDINATOR,
    R.SCHOLARSHIP_COORDINATOR,
)

_TEAM_STAFF = (
    R.SYSTEM_ADMIN,
    R.LEADERSHIP_COORDINATOR,
    R.EVENT_COORDINATOR,
    R.MISSION_COORDINATOR,
    R.RETREAT_COORDINATOR,
    R.ACCESS_ADMINISTRATOR,
)

_EVENT_EDITORS = (
    R.SYSTEM_ADMIN,
    R.LEADERSHIP_COORDINATOR,
    R.EVENT_COORDINATOR,
    R.MISSION_COORDINATOR,
    R.RETREAT_COORDINATOR,
)

# People who sit on a committee and take part in its work.
_COMMITTEE_WORKERS = (R.COMMITTEE_MEMBER, R.FINANCE_OFFICER, R.FINANCE_APPROVER)
_COMMITTEE_OVERSEERS = (R.SYSTEM_ADMIN, R.ACCESS_ADMINISTRATOR, R.LEADERSHIP_COORDINATOR)
_CUSTODIANS = (R.SYSTEM_ADMIN, R.SAFEGUARDING_FOCAL_POINT)
_DONOR_STAFF = (R.SYSTEM_ADMIN, R.LEADERSHIP_COORDINATOR, R.RECORDS_STEWARD)
# Everyone but guests, whose access is pinned to records, and observers, who only watch a committee's work.
_CHAT_USERS = tuple(role for role in Role if role not in {R.EXTERNAL_GUEST, R.COMMITTEE_OBSERVER})
_CHAT_OPENERS = tuple(role for role in _CHAT_USERS if role not in EXTERNAL_ROLES)

RULES: Mapping[Action, Rule] = {
    Action.BENEFICIARY_EDIT: _rule(
        "pol.beneficiary.edit.v2",
        "Only authorized records or programme staff can modify beneficiary records.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
    ),
    Action.BENEFICIARY_DELETE: _rule(
        "pol.beneficiary.delete.v2",
        "Only a system admin or records steward can permanently delete an archived beneficiary.",
        R.SYSTEM_ADMIN,
        R.RECORDS_STEWARD,
    ),
    Action.BENEFICIARY_CONTACT: _rule(
        "pol.beneficiary.contact.v2",
        "Only authorized programme, mentoring, or school liaison staff can log contacts or send messages.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
        R.MENTOR_SURVEY_COORDINATOR,
    ),
    Action.BENEFICIARY_SUPPORT_CASE: _rule(
        "pol.beneficiary.supportCase.v2",
        "Only authorized programme, mentoring, or safeguarding staff can open a support case.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.MENTOR_SURVEY_COORDINATOR,
        R.SAFEGUARDING_FOCAL_POINT,
    ),
    Action.BENEFICIARY_NOTE: _rule(
        "pol.beneficiary.note.v2",
        "Only authorized programme, mentoring, or safeguarding staff can add family or member notes.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
        R.MENTOR_SURVEY_COORDINATOR,
        R.SAFEGUARDING_FOCAL_POINT,
    ),
    Action.EDUCATION_RECORD: _rule(
        "pol.education.record.v2",
        "Only authorized records, programme, or school liaison staff can upload report cards or record observations.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
        R.SCHOOL_LIAISON,
    ),
    Action.EVENT_VIEW: _rule(
        "pol.event.view.v1",
        "Only people who work on events can see them.",
        *_EVENT_EDITORS,
        R.US_BOARD_LIAISON,
        R.GRADUATE_FACILITATOR,
        R.MISSION_TEAM_MEMBER,
        R.SAFEGUARDING_FOCAL_POINT,
    ),
    Action.EVENT_EDIT: _rule(
        "pol.event.edit.v2",
        "Only an event, mission, or retreat coordinator can create or edit events.",
        *_EVENT_EDITORS,
    ),
    Action.EVENT_DELETE: _rule(
        "pol.event.delete.v2", "Only a system admin can permanently delete an archived event.", R.SYSTEM_ADMIN
    ),
    Action.TEAM_MANAGE: _rule(
        "pol.team.manage.v2",
        "Only authorized coordinators or administrators can manage team members and duties.",
        *_TEAM_STAFF,
    ),
    Action.TEAM_VIEW: _rule(
        "pol.team.view.v1",
        "Only authorized coordinators or administrators can see team members and duties.",
        *_TEAM_STAFF,
    ),
    Action.TEAM_DELETE: _rule(
        "pol.team.delete.v1", "Only a system admin can permanently delete a team member.", R.SYSTEM_ADMIN
    ),
    Action.SETTINGS_RESET: _rule(
        "pol.settings.reset.v2",
        "Only a system admin or technical operator can reset demo data.",
        R.SYSTEM_ADMIN,
        R.TECHNICAL_OPERATOR,
    ),
    Action.PORTAL_PREVIEW: _rule(
        "pol.portal.preview.v2",
        "Only administrators or scholarship coordinators can preview another graduate portal.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.SCHOLARSHIP_COORDINATOR,
    ),
    Action.MISSION_EDIT_PLANNED_COUNT: _rule(
        "pol.mission.editPlannedCount.v2",
        "Only a mission or retreat coordinator can change a planned count.",
        R.SYSTEM_ADMIN,
        R.MISSION_COORDINATOR,
        R.RETREAT_COORDINATOR,
    ),
    Action.MISSION_RECORD_ATTENDANCE: _rule(
        "pol.mission.recordAttendance.v1",
        "Only event staff and facilitators can record attendance.",
        *_EVENT_EDITORS,
        R.GRADUATE_FACILITATOR,
    ),
    Action.MISSION_APPROVE_PLAN: _rule(
        "pol.mission.approvePlan.v1",
        "Only a mission or leadership coordinator can decide on a mission plan.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.MISSION_COORDINATOR,
    ),
    # Used with safeguarding sensitivity, so all but the focal point also need an explicit safeguarding grant.
    Action.MISSION_APPROVE_SAFEGUARDING: _rule(
        "pol.mission.approveSafeguarding.v1",
        "Only someone cleared for safeguarding can decide on the safeguarding of a mission plan.",
        R.SAFEGUARDING_FOCAL_POINT,
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.MISSION_COORDINATOR,
    ),
    Action.MISSION_EXPORT_PACK: _rule(
        "pol.mission.exportPack.v1",
        "Only a mission or leadership coordinator can prepare an operations pack.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.MISSION_COORDINATOR,
    ),
    Action.ALLOCATION_APPROVE: _rule(
        "pol.allocation.approve.v2",
        "Only a mission coordinator can approve an allocation.",
        R.SYSTEM_ADMIN,
        R.MISSION_COORDINATOR,
    ),
    Action.ALLOCATION_WITHDRAW_APPROVAL: _rule(
        "pol.allocation.withdrawApproval.v2",
        "Only a mission coordinator can withdraw an approval.",
        R.SYSTEM_ADMIN,
        R.MISSION_COORDINATOR,
    ),
    Action.ALLOCATION_ARCHIVE: _rule(
        "pol.allocation.archive.v2",
        "Only a mission coordinator can archive an allocation.",
        R.SYSTEM_ADMIN,
        R.MISSION_COORDINATOR,
    ),
    Action.ALLOCATION_DELETE: _rule(
        "pol.allocation.delete.v2",
        "Only a system admin can permanently delete an archived allocation.",
        R.SYSTEM_ADMIN,
    ),
    Action.BUDGET_EDIT: _rule(
        "pol.budget.edit.v2",
        "Only an authorized coordinator can change event budgets or financial records.",
        R.SYSTEM_ADMIN,
        R.MISSION_COORDINATOR,
        R.EVENT_COORDINATOR,
    ),
    Action.BUDGET_DELETE: _rule(
        "pol.budget.delete.v2", "Only a system admin can permanently delete an archived budget item.", R.SYSTEM_ADMIN
    ),
    Action.ALLOCATION_EDIT: _rule(
        "pol.allocation.edit.v1",
        "Only a mission coordinator can change an allocation.",
        R.SYSTEM_ADMIN,
        R.MISSION_COORDINATOR,
    ),
    Action.ALLOCATION_DISBURSE: _rule(
        "pol.allocation.disburse.v1",
        "Only a leadership coordinator or system admin can pay out an allocation.",
        *_FUND_KEEPERS,
    ),
    Action.FINANCE_VIEW: _rule(
        "pol.finance.view.v1",
        "Only event, mission, retreat or leadership coordinators can see an event's finances.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.EVENT_COORDINATOR,
        R.MISSION_COORDINATOR,
        R.RETREAT_COORDINATOR,
    ),
    Action.FINANCE_POOL_VIEW: _rule(
        "pol.finance.pool.view.v1",
        "Only a leadership coordinator or system admin can see fund pools.",
        *_FUND_KEEPERS,
    ),
    Action.FINANCE_POOL_MANAGE: _rule(
        "pol.finance.pool.manage.v1",
        "Only a leadership coordinator or system admin can manage fund pools.",
        *_FUND_KEEPERS,
    ),
    Action.FINANCE_POOL_WITHDRAW_REQUEST: _rule(
        "pol.finance.pool.withdrawRequest.v1",
        "Only a leadership coordinator or system admin can ask for a withdrawal.",
        *_FUND_KEEPERS,
    ),
    Action.FINANCE_POOL_WITHDRAW_APPROVE: _rule(
        "pol.finance.pool.withdrawApprove.v1",
        "Only a leadership coordinator or system admin can decide a withdrawal.",
        *_FUND_KEEPERS,
    ),
    Action.FINANCE_BUDGET_VIEW: _rule(
        "pol.finance.budget.view.v1",
        "Only a committee's own members and the people who keep the funds can see its budgets.",
        *_FUND_KEEPERS,
        *_COMMITTEE_WORKERS,
        R.COMMITTEE_OBSERVER,
    ),
    Action.FINANCE_BUDGET_KEEP: _rule(
        "pol.finance.budget.keep.v1",
        "Only a committee's treasurer can prepare its budget and commit money under it.",
        R.COMMITTEE_MEMBER,
        R.FINANCE_OFFICER,
    ),
    Action.FINANCE_BUDGET_APPROVE: _rule(
        "pol.finance.budget.approve.v1",
        "Only a committee's chair or approver can agree to its budget and the changes to it.",
        R.COMMITTEE_MEMBER,
        R.FINANCE_APPROVER,
    ),
    Action.FINANCE_LEDGER_VIEW: _rule(
        "pol.finance.ledger.view.v1",
        "Only finance staff, leadership coordinators and US board liaisons can see the general ledger.",
        R.FINANCE_OFFICER,
        R.FINANCE_APPROVER,
        R.LEADERSHIP_COORDINATOR,
        R.US_BOARD_LIAISON,
    ),
    Action.FINANCE_LEDGER_KEEP: _rule(
        "pol.finance.ledger.keep.v1",
        "Only a finance officer or leadership coordinator can prepare entries and close fiscal periods.",
        R.FINANCE_OFFICER,
        R.LEADERSHIP_COORDINATOR,
    ),
    Action.FINANCE_LEDGER_APPROVE: _rule(
        "pol.finance.ledger.approve.v1",
        "Only a finance approver or leadership coordinator can approve entries and closed fiscal periods.",
        R.FINANCE_APPROVER,
        R.LEADERSHIP_COORDINATOR,
    ),
    Action.EXPORT_REQUEST: _rule(
        "pol.export.request.v2",
        "Your role does not include export permission.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
    ),
    Action.SCHOLARSHIP_VIEW: _rule(
        "pol.scholarship.view.v1",
        "Only authorized programme staff and assigned reviewers can view scholarship applications.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
        R.SCHOLARSHIP_REVIEWER,
        R.SCHOLARSHIP_APPROVER,
    ),
    Action.SCHOLARSHIP_MANAGE: _rule(
        "pol.scholarship.manage.v2",
        "Only a scholarship or leadership coordinator can assign reviewers or manage awards.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.SCHOLARSHIP_COORDINATOR,
    ),
    Action.SCHOLARSHIP_RECOMMEND: _rule(
        "pol.scholarship.recommend.v2",
        "Only an assigned scholarship reviewer or coordinator can record a recommendation.",
        R.SYSTEM_ADMIN,
        R.SCHOLARSHIP_REVIEWER,
        R.SCHOLARSHIP_COORDINATOR,
        R.SCHOLARSHIP_APPROVER,
    ),
    Action.SCHOLARSHIP_DECIDE: _rule(
        "pol.scholarship.decide.v2",
        "Only a scholarship approver can finalize a decision.",
        R.SYSTEM_ADMIN,
        R.SCHOLARSHIP_APPROVER,
    ),
    Action.SCHOLARSHIP_RECONSIDER: _rule(
        "pol.scholarship.reconsider.v2",
        "Only a scholarship approver can reopen a decided application.",
        R.SYSTEM_ADMIN,
        R.SCHOLARSHIP_APPROVER,
    ),
    Action.PORTAL_SCHOLARSHIP_WRITE: _rule(
        "pol.portal.scholarshipWrite.v1",
        "Only the graduate can apply for a scholarship or change their application.",
        R.GRADUATE,
    ),
    Action.ACCESS_VIEW: _rule(
        "pol.access.view.v1",
        "Only access administrators can view invitations and grants.",
        R.SYSTEM_ADMIN,
        R.ACCESS_ADMINISTRATOR,
        R.TECHNICAL_OPERATOR,
        R.LEADERSHIP_COORDINATOR,
    ),
    Action.ACCESS_INVITE: _rule(
        "pol.access.invite.v1", "Only access administrators can invite people.", *_ACCESS_ADMINS
    ),
    Action.ACCESS_GRANT: _rule("pol.access.grant.v1", "Only access administrators can assign roles.", *_ACCESS_ADMINS),
    Action.ACCESS_GRANT_PRIVILEGED: _rule(
        "pol.access.grantPrivileged.v1", "Only a system admin can assign a privileged role.", R.SYSTEM_ADMIN
    ),
    Action.ACCESS_REVOKE: _rule(
        "pol.access.revoke.v1", "Only access administrators can revoke invitations or roles.", *_ACCESS_ADMINS
    ),
    Action.USER_DISABLE: _rule(
        "pol.user.disable.v1", "Only access administrators can disable accounts.", *_ACCESS_ADMINS
    ),
    Action.MFA_RECOVERY_REQUEST: _rule(
        "pol.mfaRecovery.request.v1",
        "Only access administrators or technical operators can open an MFA recovery.",
        R.SYSTEM_ADMIN,
        R.ACCESS_ADMINISTRATOR,
        R.TECHNICAL_OPERATOR,
    ),
    Action.MFA_RECOVERY_DECIDE: _rule(
        "pol.mfaRecovery.decide.v1",
        "Only access administrators can approve or reject an MFA recovery.",
        *_ACCESS_ADMINS,
    ),
    Action.ACCESS_REQUEST_DECIDE: _rule(
        "pol.access.decideRequest.v1",
        "Only access administrators can resolve or decline an access request.",
        *_ACCESS_ADMINS,
    ),
    Action.ACCESS_SCOPE_MANAGE: _rule(
        "pol.access.manageScopes.v1",
        "Only access administrators can register events, schools and retreats.",
        *_ACCESS_ADMINS,
    ),
    Action.EXPORT_APPROVE: _rule(
        "pol.export.approve.v2",
        "Only a system admin, leadership coordinator or records steward can approve an export.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
    ),
    Action.PUBLICATION_PREPARE: _rule(
        "pol.publication.prepare.v2",
        "Only leadership, records or content editing staff can prepare public figures.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.CONTENT_EDITOR,
    ),
    Action.PUBLICATION_PUBLISH: _rule(
        "pol.publication.publish.v2",
        "Only a system admin, leadership coordinator or content approver can publish figures.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.CONTENT_APPROVER,
    ),
    Action.IMPORT_MANAGE: _rule(
        "pol.import.manage.v1",
        "Only a records steward or system admin can upload imports.",
        R.SYSTEM_ADMIN,
        R.RECORDS_STEWARD,
    ),
    Action.IMPORT_COMMIT: _rule(
        "pol.import.commit.v1",
        "Only a records steward or system admin can apply an import.",
        R.SYSTEM_ADMIN,
        R.RECORDS_STEWARD,
    ),
    Action.ERASURE_REQUEST: _rule(
        "pol.erasure.request.v1",
        "Only a records steward or system admin can ask for a person's data to be erased.",
        R.SYSTEM_ADMIN,
        R.RECORDS_STEWARD,
    ),
    Action.ERASURE_DECIDE: _rule(
        "pol.erasure.decide.v1", "Only a system admin can approve an erasure.", R.SYSTEM_ADMIN
    ),
    Action.LEGAL_HOLD_MANAGE: _rule(
        "pol.legalHold.manage.v1",
        "Only a records steward, safeguarding focal point or system admin can manage legal holds.",
        R.SYSTEM_ADMIN,
        R.RECORDS_STEWARD,
        R.SAFEGUARDING_FOCAL_POINT,
    ),
    Action.ACCOUNT_RELEASE: _rule(
        "pol.account.release.v1", "Only access administrators can reopen a closed account.", *_ACCESS_ADMINS
    ),
    Action.SCHOOL_VIEW: _rule(
        "pol.school.view.v1",
        "Only programme or school staff can see school records.",
        *_PROGRAMME_STAFF,
        R.SCHOOL_LIAISON,
        R.SCHOOL_REPRESENTATIVE,
    ),
    Action.SCHOOL_MANAGE: _rule(
        "pol.school.manage.v1",
        "Only authorized records staff can create or change schools.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
    ),
    Action.BENEFICIARY_VIEW: _rule(
        "pol.beneficiary.view.v1",
        "Only programme or school liaison staff can see beneficiary records.",
        *_PROGRAMME_STAFF,
        R.SCHOOL_LIAISON,
    ),
    Action.BENEFICIARY_VIEW_FAMILY: _rule(
        "pol.beneficiary.viewFamily.v1", "Only programme staff can see family records.", *_PROGRAMME_STAFF
    ),
    Action.BENEFICIARY_LINK_ACCOUNT: _rule(
        "pol.beneficiary.linkAccount.v1",
        "Only a system admin or records steward can link an account to a beneficiary.",
        R.SYSTEM_ADMIN,
        R.RECORDS_STEWARD,
    ),
    Action.BENEFICIARY_DECIDE_MERGE: _rule(
        "pol.beneficiary.decideMerge.v1",
        "Only a system admin, leadership coordinator or records steward can decide a merge.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
    ),
    Action.EDUCATION_VIEW: _rule(
        "pol.education.view.v1",
        "Only programme or school liaison staff can see academic records.",
        *_PROGRAMME_STAFF,
        R.SCHOOL_LIAISON,
    ),
    Action.SURVEY_VIEW: _rule(
        "pol.survey.view.v1",
        "Only authorized programme or mentoring staff can see survey answers.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
        R.MENTOR_SURVEY_COORDINATOR,
    ),
    Action.SURVEY_MANAGE: _rule(
        "pol.survey.manage.v1",
        "Only authorized programme or mentoring staff can assign surveys.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.SCHOLARSHIP_COORDINATOR,
        R.MENTOR_SURVEY_COORDINATOR,
    ),
    Action.SURVEY_EVIDENCE: _rule(
        "pol.survey.evidence.v1",
        "Only the graduate who answers a survey, and staff who read its answers, can open files sent with it.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
        R.MENTOR_SURVEY_COORDINATOR,
        R.GRADUATE,
        R.GRADUATE_FACILITATOR,
    ),
    Action.TRANSCRIPT_VIEW: _rule(
        "pol.transcript.view.v1",
        "Only authorized records or scholarship staff can see transcripts.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
        R.SCHOLARSHIP_REVIEWER,
        R.SCHOLARSHIP_APPROVER,
    ),
    Action.TRANSCRIPT_REVIEW: _rule(
        "pol.transcript.review.v1",
        "Only authorized records or scholarship staff can check transcripts.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
    ),
    Action.THREAD_VIEW: _rule(
        "pol.thread.view.v1",
        "Only authorized programme or mentoring staff can read graduate conversations.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
        R.SCHOLARSHIP_COORDINATOR,
        R.MENTOR_SURVEY_COORDINATOR,
    ),
    Action.PORTAL_SURVEY_SUBMIT: _rule(
        "pol.portal.survey.submit.v1", "Only the graduate who owns this survey can submit answers.", *_SELF_SERVICE
    ),
    Action.PORTAL_TRANSCRIPT_UPLOAD: _rule(
        "pol.portal.transcript.upload.v1",
        "Only the graduate who owns this profile can upload a transcript.",
        *_SELF_SERVICE,
    ),
    Action.PORTAL_MESSAGE_MANAGE: _rule(
        "pol.portal.message.manage.v1", "Only the owner of this inbox can change its messages.", *_SELF_SERVICE
    ),
    Action.SAFEGUARDING_PROPOSE: _rule(
        "pol.safeguarding.propose.v1",
        "Only a system admin or safeguarding focal point can propose someone for safeguarding work.",
        *_CUSTODIANS,
    ),
    Action.SAFEGUARDING_APPROVE: _rule(
        "pol.safeguarding.approve.v1",
        "Only a system admin or safeguarding focal point can approve someone for safeguarding work.",
        *_CUSTODIANS,
    ),
    Action.WORKSPACE_VIEW: _rule(
        "pol.workspace.view.v1",
        "Only its members and the people who oversee committees can see a committee.",
        *_COMMITTEE_OVERSEERS,
        *_COMMITTEE_WORKERS,
        R.COMMITTEE_OBSERVER,
        R.SAFEGUARDING_FOCAL_POINT,
    ),
    Action.WORKSPACE_CREATE: _rule(
        "pol.workspace.create.v1", "Only access administrators can set up a committee.", *_ACCESS_ADMINS
    ),
    Action.WORKSPACE_APPOINT: _rule(
        "pol.workspace.appoint.v1",
        "Only an access administrator or the chair can change who sits on a committee.",
        *_ACCESS_ADMINS,
        R.COMMITTEE_MEMBER,
    ),
    Action.WORKSPACE_TAKE_PART: _rule(
        "pol.workspace.takePart.v1", "Only members of this committee can take part in its work.", *_COMMITTEE_WORKERS
    ),
    Action.COLLABORATION_VIEW: _rule(
        "pol.collaboration.view.v1",
        "Only members of the committees involved can see what they share.",
        *_COMMITTEE_WORKERS,
        R.COMMITTEE_OBSERVER,
    ),
    Action.COLLABORATION_MANAGE: _rule(
        "pol.collaboration.manage.v1",
        "Only a chair or secretary can decide what their committee shares.",
        *_COMMITTEE_WORKERS,
    ),
    Action.COORDINATION_VIEW: _rule(
        "pol.coordination.view.v1",
        "Only committee members and programme leaders can see the shared calendar.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        *_COMMITTEE_WORKERS,
    ),
    Action.COORDINATION_PLAN: _rule(
        "pol.coordination.plan.v1",
        "Only members of a committee can plan its school visits and contacts.",
        *_COMMITTEE_WORKERS,
        # On a school visit pinned to them, and nothing else.
        R.EXTERNAL_GUEST,
    ),
    Action.WORKSPACE_VIEW_PINNED: _rule(
        "pol.workspace.viewPinned.v1", "Only guests of a committee have records pinned for them.", R.EXTERNAL_GUEST
    ),
    Action.MAJORITY_VIEW: _rule(
        "pol.majority.view.v1",
        "Only records or programme leaders can see who is becoming an adult.",
        R.SYSTEM_ADMIN,
        R.LEADERSHIP_COORDINATOR,
        R.RECORDS_STEWARD,
    ),
    Action.MAJORITY_VERIFY: _rule(
        "pol.majority.verify.v1",
        "Only a records steward or system admin can confirm a date of birth.",
        R.SYSTEM_ADMIN,
        R.RECORDS_STEWARD,
    ),
    Action.MAJORITY_INVITE: _rule(
        "pol.majority.invite.v1", "Only a system admin can open a portal for a new adult.", R.SYSTEM_ADMIN
    ),
    Action.PORTAL_ADULT_CONSENT: _rule(
        "pol.portal.adultConsent.v1",
        "Only the person themselves can give this consent.",
        R.GRADUATE,
        R.GRADUATE_FACILITATOR,
    ),
    Action.DONOR_VIEW: _rule(
        "pol.donor.view.v1", "Only leadership or records staff can see donor records.", *_DONOR_STAFF
    ),
    Action.DONOR_MANAGE: _rule(
        "pol.donor.manage.v1",
        "Only a leadership coordinator or system admin can change donor records.",
        *_FUND_KEEPERS,
    ),
    Action.DONOR_REPORT_OPEN: _rule(
        "pol.donor.openReport.v1",
        "Only the donor a report was written for and donor staff can open it.",
        *_DONOR_STAFF,
        R.DONOR_PARTNER,
    ),
    Action.DONOR_FIGURES_PREPARE: _rule(
        "pol.donor.prepareFigures.v1",
        "Only leadership or records staff can prepare figures for a donor.",
        *_DONOR_STAFF,
    ),
    Action.DONOR_FIGURES_PUBLISH: _rule(
        "pol.donor.publishFigures.v1",
        "Only a leadership coordinator or system admin can publish figures to a donor.",
        *_FUND_KEEPERS,
    ),
    Action.DONOR_PORTAL_VIEW: _rule(
        "pol.donor.viewPortal.v1", "Only a donor partner has a donor portal.", R.DONOR_PARTNER
    ),
    Action.SPONSORSHIP_POLICY_VIEW: _rule(
        "pol.sponsorship.viewPolicy.v1",
        "Only donor staff and custodians can see sponsorship policies.",
        *_DONOR_STAFF,
        R.SAFEGUARDING_FOCAL_POINT,
    ),
    Action.SPONSORSHIP_POLICY_PROPOSE: _rule(
        "pol.sponsorship.proposePolicy.v1",
        "Only a system admin or safeguarding focal point can propose or end a sponsorship policy.",
        *_CUSTODIANS,
    ),
    Action.SPONSORSHIP_POLICY_APPROVE: _rule(
        "pol.sponsorship.approvePolicy.v1",
        "Only a system admin or safeguarding focal point can approve a sponsorship policy.",
        *_CUSTODIANS,
    ),
    Action.SPONSORSHIP_CARD_PREPARE: _rule(
        "pol.sponsorship.prepareCard.v1",
        "Only leadership or records staff can prepare or withdraw a sponsorship card.",
        *_DONOR_STAFF,
    ),
    Action.SPONSORSHIP_CARD_APPROVE: _rule(
        "pol.sponsorship.approveCard.v1",
        "Only leadership or records staff can approve a sponsorship card.",
        *_DONOR_STAFF,
    ),
    Action.PORTAL_SPONSORSHIP_CONSENT: _rule(
        "pol.portal.sponsorshipConsent.v1",
        "Only the person themselves can decide what a sponsor learns about them.",
        R.GRADUATE,
        R.GRADUATE_FACILITATOR,
    ),
    Action.CHAT_USE: _rule("pol.chat.use.v1", "Your access does not include conversations.", *_CHAT_USERS),
    Action.CHAT_ROOM_OPEN: _rule("pol.chat.openRoom.v1", "Only staff can start a conversation.", *_CHAT_OPENERS),
    Action.CHAT_SAFEGUARD: _rule(
        "pol.chat.safeguard.v1",
        "Only a safeguarding custodian can handle reported conversations.",
        *_CUSTODIANS,
    ),
    Action.CALL_START: _rule("pol.call.start.v1", "Only staff can start a call.", *_CHAT_OPENERS),
    Action.CALL_RECORD: _rule(
        "pol.call.record.v1",
        "Only an officer of the board can agree to its recording.",
        R.COMMITTEE_MEMBER,
        R.FINANCE_OFFICER,
        R.FINANCE_APPROVER,
    ),
}


def scope_label_key(kind: str, scope_id: uuid.UUID | None, ref: str) -> str:
    """What identifies a scope known only by its label; empty when the kind or the id already does."""
    if kind == ScopeType.ORGANIZATION or scope_id is not None:
        return ""
    return fold_label(ref)


@dataclass(frozen=True, slots=True)
class ScopeRef:
    kind: ScopeType
    scope_id: uuid.UUID | None = None
    ref: str = ""

    def same_target(self, other: ScopeRef) -> bool:
        if self.kind != other.kind:
            return False
        if self.kind == ScopeType.ORGANIZATION:
            return True
        if self.scope_id is not None or other.scope_id is not None:
            return self.scope_id == other.scope_id
        key = fold_label(self.ref)
        return bool(key) and key == fold_label(other.ref)


ORGANIZATION = ScopeRef(ScopeType.ORGANIZATION)


@dataclass(frozen=True, slots=True)
class GrantFacts:
    role: Role
    scope: ScopeRef
    include_descendants: bool = False
    sensitivity_tier: SensitivityTier = SensitivityTier.STANDARD
    has_safeguarding_grant: bool = False
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    revoked: bool = False
    grant_id: uuid.UUID | None = None
    # Opens the records it is pinned to, and never a scope.
    is_resource_pinned: bool = False

    def is_live(self, now: datetime) -> bool:
        if self.revoked:
            return False
        if self.valid_from is not None and self.valid_from > now:
            return False
        return self.valid_until is None or self.valid_until > now

    def covers(self, target: ScopeRef, ancestors: Iterable[ScopeRef]) -> bool:
        if self.is_resource_pinned:
            return False
        if self.scope.kind == ScopeType.ORGANIZATION:
            # Defence in depth: the database also refuses these grants.
            return self.role not in ORGANIZATION_SCOPE_FORBIDDEN_ROLES
        if self.scope.same_target(target):
            return True
        return (
            self.include_descendants
            and self.scope.kind in EXTENDABLE_SCOPES
            and any(self.scope.same_target(ancestor) for ancestor in ancestors)
        )

    def clears(self, sensitivity: SensitivityTier) -> bool:
        if self.has_safeguarding_grant or self.role in SAFEGUARDING_CLEARED_ROLES:
            return True
        # The safeguarding tier alone never opens safeguarding records; that takes the explicit grant.
        if sensitivity == SensitivityTier.SAFEGUARDING:
            return False
        return TIER_RANK[self.sensitivity_tier] >= TIER_RANK[sensitivity]


@dataclass(frozen=True, slots=True)
class Actor:
    actor_id: uuid.UUID
    member_id: str = ""
    grants: tuple[GrantFacts, ...] = ()

    def identifiers(self) -> frozenset[str]:
        return frozenset(value for value in (str(self.actor_id), self.member_id.strip()) if value)


@dataclass(frozen=True, slots=True)
class AuthorizationContext:
    now: datetime
    # None means the action is organization-wide.
    required_scope: ScopeRef | None = None
    # Parent scopes of the target, for include_descendants grants (for example the event a retreat day belongs to).
    scope_ancestors: tuple[ScopeRef, ...] = ()
    owner_member_id: str | None = None
    disallow_actor_ids: frozenset[str] = field(default_factory=frozenset)
    conflicted_member_ids: frozenset[str] = field(default_factory=frozenset)
    sensitivity: SensitivityTier = SensitivityTier.STANDARD
    # The action hands out coverage of the target's child activities, which the actor must hold too.
    delegates_descendants: bool = False


@dataclass(frozen=True, slots=True)
class PolicyDecision:
    allowed: bool
    policy_id: str
    refusal: str | None
    grant: GrantFacts | None = None


def _deny(rule: Rule, reason: str, refusal: str) -> PolicyDecision:
    return PolicyDecision(allowed=False, policy_id=f"{rule.policy_id}:{reason}", refusal=refusal)


def has_role_for(actor: Actor, action: Action, now: datetime) -> bool:
    """True when the actor holds a live grant whose role may perform ``action`` in some scope."""
    rule = RULES.get(action)
    return rule is not None and any(g.is_live(now) and g.role in rule.roles for g in actor.grants)


def evaluate_policy(actor: Actor, action: Action, context: AuthorizationContext) -> PolicyDecision:
    rule = RULES.get(action)
    if rule is None:
        return PolicyDecision(
            allowed=False, policy_id="pol.deny.unknown-action", refusal="This action is not permitted."
        )

    role_grants = [grant for grant in actor.grants if grant.role in rule.roles]
    live = [grant for grant in role_grants if grant.is_live(context.now)]
    if not live:
        if role_grants:
            return _deny(rule, "grant-expired", "Your access grant has expired. Request a renewal to continue.")
        return _deny(rule, "role-denied", rule.refusal)

    identifiers = actor.identifiers()
    if context.conflicted_member_ids & identifiers:
        return _deny(
            rule, "conflict-recusal", "You are recused from this record due to a declared conflict of interest."
        )
    if context.disallow_actor_ids & identifiers:
        return _deny(
            rule,
            "separation-of-duties",
            "Separation of duties prevents you from acting on a record you authored or requested.",
        )

    target = context.required_scope or ORGANIZATION
    in_scope = [grant for grant in live if grant.covers(target, context.scope_ancestors)]
    if not in_scope:
        return _deny(rule, "out-of-scope", "This record is outside your assigned operational scope.")

    cleared = [grant for grant in in_scope if grant.clears(context.sensitivity)]
    if not cleared:
        if context.sensitivity == SensitivityTier.SAFEGUARDING:
            return _deny(rule, "safeguarding-denied", "This safeguarding record requires an active safeguarding grant.")
        return _deny(rule, "sensitivity-denied", "This record needs a higher sensitivity clearance.")

    if context.delegates_descendants:
        cleared = [g for g in cleared if g.scope.kind == ScopeType.ORGANIZATION or g.include_descendants]
        if not cleared:
            return _deny(rule, "out-of-scope", "You can only include child activities that you cover yourself.")

    if context.owner_member_id is not None:
        owner = context.owner_member_id.strip()
        org_wide = [grant for grant in cleared if grant.scope.kind == ScopeType.ORGANIZATION]
        if not org_wide and (not owner or owner not in identifiers):
            return _deny(rule, "owner-mismatch", "You can only perform this action on your own record.")
        cleared = org_wide or cleared

    return PolicyDecision(allowed=True, policy_id=rule.policy_id, refusal=None, grant=cleared[0])


def authority_ends(actor: Actor, action: Action, context: AuthorizationContext) -> datetime | None:
    """When the actor's own authority for this runs out, or None while any of it has no end. Access given to
    someone else may not outlast it."""
    target = context.required_scope or ORGANIZATION
    ends = [
        grant.valid_until
        for grant in actor.grants
        if grant.role in RULES[action].roles
        and grant.is_live(context.now)
        and grant.covers(target, context.scope_ancestors)
    ]
    dated = [end for end in ends if end is not None]
    return max(dated) if dated and len(dated) == len(ends) else None


def assert_allowed(actor: Actor, action: Action, context: AuthorizationContext) -> PolicyDecision:
    decision = evaluate_policy(actor, action, context)
    if not decision.allowed:
        raise PermissionDeniedError(decision.refusal, details={"policy_id": decision.policy_id})
    return decision
