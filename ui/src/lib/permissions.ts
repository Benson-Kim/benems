import { isServerApiMode } from './apiMode'
import { UserFacingError } from './errors'
import type { DutyScope } from './missionTypes'
import { roleNames, type RoleName } from './roleDefinitions'
import { normalizeRoutePathname } from './routeState'
import type { signedInUser } from './session'

export type Actor = Pick<typeof signedInUser, 'role'> &
  Partial<Pick<typeof signedInUser, 'memberId' | 'scope'>> & {
    /** ISO-8601 expiry of the actor's active RoleGrant; an invalid or past value denies everything. */
    grantExpiresAt?: string | null
    /** False for a signed-out or still-loading session: every check fails closed. */
    authenticated?: boolean
  }

export type SensitivityTier = 'standard' | 'restricted' | 'safeguarding'

export interface AuthorizationContext {
  /** Required scope (organization, event, or school) for the target record. */
  requiredScope?: DutyScope
  /** Owner member/beneficiary ID when self-service ownership applies. */
  ownerMemberId?: string
  /** Member IDs barred by separation of duties (e.g., drafter cannot approve). */
  disallowActorIds?: readonly string[]
  /** Member IDs recused due to conflict of interest (e.g., PSS reviewer). */
  conflictedMemberIds?: readonly string[]
  /** Data classification of the target resource. */
  sensitivity?: SensitivityTier
  /** Explicit safeguarding grant flag for safeguarding-tier records. */
  hasSafeguardingGrant?: boolean
  /** ISO-8601 expiration timestamp of the active RoleGrant, if time-bounded. */
  grantExpiresAt?: string | null
  /** Reference clock for deterministic testing (defaults to Date.now()). */
  now?: Date
}

export interface PolicyDecision {
  allowed: boolean
  policyId: string
  refusal: string | null
}

export type Action =
  | 'beneficiary.edit'
  | 'beneficiary.delete'
  | 'beneficiary.contact'
  | 'beneficiary.supportCase'
  | 'beneficiary.note'
  | 'education.record'
  | 'event.edit'
  | 'event.delete'
  | 'team.manage'
  | 'team.delete'
  | 'settings.reset'
  | 'portal.preview'
  | 'mission.editPlannedCount'
  | 'mission.end'
  | 'allocation.approve'
  | 'allocation.withdrawApproval'
  | 'allocation.edit'
  | 'allocation.disburse'
  | 'allocation.archive'
  | 'allocation.delete'
  | 'budget.edit'
  | 'budget.delete'
  | 'finance.view'
  | 'finance.pool.view'
  | 'finance.pool.manage'
  | 'finance.pool.withdrawRequest'
  | 'finance.pool.withdrawApprove'
  | 'finance.ledger.view'
  | 'finance.ledger.keep'
  | 'finance.ledger.approve'
  | 'export.request'
  | 'export.approve'
  | 'publication.prepare'
  | 'publication.publish'
  | 'scholarship.manage'
  | 'scholarship.view'
  | 'scholarship.recommend'
  | 'scholarship.decide'
  | 'scholarship.reconsider'
  | 'survey.view'
  | 'survey.manage'
  | 'portal.survey.submit'
  | 'portal.transcript.upload'
  | 'portal.message.manage'
  | 'portal.application.manage'
  | 'thread.view'
  | 'mfa.recover'
  | 'access.view'
  | 'access.decide'
  | 'access.roster'
  | 'access.invite'
  | 'access.grant'
  | 'access.grantPrivileged'
  | 'access.revoke'
  | 'access.manageScopes'
  | 'workspace.view'
  | 'workspace.create'
  | 'workspace.appoint'
  | 'workspace.takePart'
  | 'workspace.viewPinned'
  | 'collaboration.view'
  | 'collaboration.manage'
  | 'coordination.view'
  | 'coordination.plan'
  | 'beneficiary.decideMerge'
  | 'school.manage'
  | 'majority.view'
  | 'majority.verify'
  | 'majority.invite'
  | 'portal.adultConsent'
  | 'portal.sponsorshipConsent'
  | 'donor.view'
  | 'donor.manage'
  | 'donor.prepareFigures'
  | 'donor.publishFigures'
  | 'donor.viewPortal'
  | 'sponsorship.viewPolicy'
  | 'sponsorship.proposePolicy'
  | 'sponsorship.approvePolicy'
  | 'sponsorship.prepareCard'
  | 'sponsorship.approveCard'
  | 'chat.use'
  | 'chat.openRoom'
  | 'chat.safeguard'
  | 'call.start'
  | 'call.record'

interface Rule {
  policyId: string
  roles: readonly string[]
  refusal: string
  /** Self-service records: only the owner may act, even with organization scope (no preview writes). */
  ownerOnly?: boolean
  /** Organization-wide actions: refused unless the actor holds ORGANIZATION scope, whatever the caller passes. */
  requiresOrgScope?: boolean
  /** The same, but only against the server. The demo narrows the records by school instead. */
  serverRequiresOrgScope?: boolean
}

/** Roles with the graduate portal: the My portal section and the self-service actions read this one list. */
const SELF_SERVICE_ROLES = [
  'Graduate',
  'Selected graduate facilitator',
  'System Admin',
  'Leadership coordinator',
  'Scholarship coordinator',
] as const

/** Fund pools belong to the whole organization, so event staff neither see them nor pay from them. */
const FUND_KEEPERS = ['System Admin', 'Leadership coordinator'] as const
const LEDGER_READERS: readonly RoleName[] = ['Finance officer', 'Finance approver', 'Leadership coordinator', 'US board liaison']

/** Seats on a committee that take part in its work. An observer only reads. */
const COMMITTEE_WORKERS = ['Committee member', 'Finance officer', 'Finance approver'] as const
const COMMITTEE_ROLES = [...COMMITTEE_WORKERS, 'Committee observer'] as const
const ACCESS_ADMINS = ['System Admin', 'Access administrator'] as const

const DONOR_STAFF = ['System Admin', 'Leadership coordinator', 'Records steward'] as const
const CUSTODIANS = ['System Admin', 'Safeguarding focal point'] as const

/** Roles that open one committee, a few of its records, one graduate or one donor, and nothing of the organization itself. */
const OUTSIDE_THE_OFFICE: readonly string[] = [...COMMITTEE_ROLES, 'External guest', 'Guardian proxy', 'Donor partner']

/** Everyone but guests, whose access is pinned to records, and observers, who only watch a committee's work. */
const CHAT_USERS = roleNames.filter((role) => role !== 'External guest' && role !== 'Committee observer')
const ONLY_INVITED: readonly string[] = ['Graduate', 'Selected graduate facilitator', 'School representative', 'Guardian proxy', 'Donor partner']

const rules: Record<Action, Rule> = {
  'beneficiary.edit': {
    policyId: 'pol.beneficiary.edit.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator'],
    refusal: 'Only authorized records or programme staff can modify beneficiary records.',
  },
  'beneficiary.delete': {
    policyId: 'pol.beneficiary.delete.v2',
    roles: ['System Admin', 'Records steward'],
    refusal: 'Only a system admin or records steward can permanently delete an archived beneficiary.',
  },
  'beneficiary.contact': {
    policyId: 'pol.beneficiary.contact.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator', 'Mentor or survey coordinator'],
    refusal: 'Only authorized programme, mentoring, or school liaison staff can log contacts or send messages.',
  },
  'thread.view': {
    policyId: 'pol.thread.view.v1',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator', 'Mentor or survey coordinator'],
    refusal: 'Only authorized programme or mentoring staff can read graduate conversations.',
  },
  'beneficiary.supportCase': {
    policyId: 'pol.beneficiary.supportCase.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Mentor or survey coordinator', 'Safeguarding focal point'],
    refusal: 'Only authorized programme, mentoring, or safeguarding staff can open a support case.',
  },
  'beneficiary.note': {
    policyId: 'pol.beneficiary.note.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator', 'Mentor or survey coordinator', 'Safeguarding focal point'],
    refusal: 'Only authorized programme, mentoring, or safeguarding staff can add family or member notes.',
  },
  'education.record': {
    policyId: 'pol.education.record.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator', 'School liaison'],
    refusal: 'Only authorized records, programme, or school liaison staff can upload report cards or record observations.',
  },
  'event.edit': {
    policyId: 'pol.event.edit.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Event coordinator', 'Mission coordinator', 'Retreat coordinator'],
    refusal: 'Only an event, mission, or retreat coordinator can create or edit events.',
  },
  'event.delete': {
    policyId: 'pol.event.delete.v2',
    roles: ['System Admin'],
    refusal: 'Only a system admin can permanently delete an archived event.',
  },
  'team.manage': {
    policyId: 'pol.team.manage.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Event coordinator', 'Mission coordinator', 'Retreat coordinator', 'Access administrator'],
    refusal: 'Only authorized coordinators or administrators can manage team members and duties.',
  },
  'team.delete': {
    policyId: 'pol.team.delete.v1',
    roles: ['System Admin'],
    refusal: 'Only a system admin with organization-wide access can permanently delete a team member.',
    requiresOrgScope: true,
  },
  'mfa.recover': {
    policyId: 'pol.mfa.recover.v1',
    roles: ['System Admin', 'Access administrator'],
    refusal: 'Only an access administrator with organization-wide access can open or decide account recovery.',
    requiresOrgScope: true,
  },
  'access.view': {
    policyId: 'pol.access.view.v1',
    roles: ['System Admin', 'Access administrator'],
    refusal: 'Only an access administrator with organization-wide access can see access requests.',
    requiresOrgScope: true,
  },
  'access.decide': {
    policyId: 'pol.access.decide.v1',
    roles: ['System Admin', 'Access administrator'],
    refusal: 'Only an access administrator with organization-wide access can decide access requests.',
    requiresOrgScope: true,
  },
  // Access administration: the server also limits each grant, invitation and scope to the scopes the
  // administrator holds, so none of these require organization scope here
  'access.roster': {
    policyId: 'pol.access.view.v1',
    roles: ['System Admin', 'Access administrator', 'Technical operator', 'Leadership coordinator'],
    refusal: 'Only access administrators can view invitations and grants.',
  },
  'access.invite': {
    policyId: 'pol.access.invite.v1',
    roles: ['System Admin', 'Access administrator'],
    refusal: 'Only access administrators can invite people.',
  },
  'access.grant': {
    policyId: 'pol.access.grant.v1',
    roles: ['System Admin', 'Access administrator'],
    refusal: 'Only access administrators can assign roles.',
  },
  'access.grantPrivileged': {
    policyId: 'pol.access.grantPrivileged.v1',
    roles: ['System Admin'],
    refusal: 'Only a system admin can assign a privileged role.',
  },
  'access.revoke': {
    policyId: 'pol.access.revoke.v1',
    roles: ['System Admin', 'Access administrator'],
    refusal: 'Only access administrators can revoke invitations or roles.',
  },
  'access.manageScopes': {
    policyId: 'pol.access.manageScopes.v1',
    roles: ['System Admin', 'Access administrator'],
    refusal: 'Only access administrators can register events, schools and retreats.',
  },
  'workspace.view': {
    policyId: 'pol.workspace.view.v1',
    roles: [...ACCESS_ADMINS, 'Leadership coordinator', ...COMMITTEE_ROLES, 'Safeguarding focal point'],
    refusal: 'Only its members and the people who oversee committees can see a committee.',
  },
  'workspace.create': {
    policyId: 'pol.workspace.create.v1',
    roles: ACCESS_ADMINS,
    refusal: 'Only access administrators can set up a committee.',
  },
  'workspace.appoint': {
    policyId: 'pol.workspace.appoint.v1',
    roles: [...ACCESS_ADMINS, 'Committee member'],
    refusal: 'Only an access administrator or the chair can change who sits on a committee.',
  },
  'workspace.takePart': {
    policyId: 'pol.workspace.takePart.v1',
    roles: COMMITTEE_WORKERS,
    refusal: 'Only members of this committee can take part in its work.',
  },
  'workspace.viewPinned': {
    policyId: 'pol.workspace.viewPinned.v1',
    roles: ['External guest'],
    refusal: 'Only guests of a committee have records pinned for them.',
  },
  'collaboration.view': {
    policyId: 'pol.collaboration.view.v1',
    roles: COMMITTEE_ROLES,
    refusal: 'Only members of the committees involved can see what they share.',
  },
  'collaboration.manage': {
    policyId: 'pol.collaboration.manage.v1',
    roles: COMMITTEE_WORKERS,
    refusal: 'Only a chair or secretary can decide what their committee shares.',
  },
  'coordination.view': {
    policyId: 'pol.coordination.view.v1',
    roles: ['System Admin', 'Leadership coordinator', ...COMMITTEE_WORKERS],
    refusal: 'Only committee members and programme leaders can see the shared calendar.',
  },
  'coordination.plan': {
    policyId: 'pol.coordination.plan.v1',
    roles: [...COMMITTEE_WORKERS, 'External guest'],
    refusal: 'Only members of a committee can plan its school visits and contacts.',
  },
  'beneficiary.decideMerge': {
    policyId: 'pol.beneficiary.decideMerge.v1',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward'],
    refusal: 'Only a system admin, leadership coordinator or records steward can decide a merge.',
  },
  'school.manage': {
    policyId: 'pol.school.manage.v1',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward'],
    refusal: 'Only authorized records staff can create or change schools.',
  },
  'majority.view': {
    policyId: 'pol.majority.view.v1',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward'],
    refusal: 'Only records or programme leaders can see who is becoming an adult.',
  },
  'majority.verify': {
    policyId: 'pol.majority.verify.v1',
    roles: ['System Admin', 'Records steward'],
    refusal: 'Only a records steward or system admin can confirm a date of birth.',
  },
  'majority.invite': {
    policyId: 'pol.majority.invite.v1',
    roles: ['System Admin'],
    refusal: 'Only a system admin can open a portal for a new adult.',
  },
  'portal.adultConsent': {
    policyId: 'pol.portal.adultConsent.v1',
    roles: ['Graduate', 'Selected graduate facilitator'],
    refusal: 'Only the person themselves can give this consent.',
  },
  'portal.sponsorshipConsent': {
    policyId: 'pol.portal.sponsorshipConsent.v1',
    roles: ['Graduate', 'Selected graduate facilitator'],
    refusal: 'Only the person themselves can decide what a sponsor learns about them.',
  },
  'donor.view': {
    policyId: 'pol.donor.view.v1',
    roles: DONOR_STAFF,
    refusal: 'Only leadership or records staff can see donor records.',
  },
  'donor.manage': {
    policyId: 'pol.donor.manage.v1',
    roles: FUND_KEEPERS,
    refusal: 'Only a leadership coordinator or system admin can change donor records.',
  },
  'donor.prepareFigures': {
    policyId: 'pol.donor.prepareFigures.v1',
    roles: DONOR_STAFF,
    refusal: 'Only leadership or records staff can prepare figures for a donor.',
  },
  'donor.publishFigures': {
    policyId: 'pol.donor.publishFigures.v1',
    roles: FUND_KEEPERS,
    refusal: 'Only a leadership coordinator or system admin can publish figures to a donor.',
  },
  'donor.viewPortal': {
    policyId: 'pol.donor.viewPortal.v1',
    roles: ['Donor partner'],
    refusal: 'Only a donor partner has a donor portal.',
  },
  'sponsorship.viewPolicy': {
    policyId: 'pol.sponsorship.viewPolicy.v1',
    roles: [...DONOR_STAFF, 'Safeguarding focal point'],
    refusal: 'Only donor staff and custodians can see sponsorship policies.',
  },
  'sponsorship.proposePolicy': {
    policyId: 'pol.sponsorship.proposePolicy.v1',
    roles: CUSTODIANS,
    refusal: 'Only a system admin or safeguarding focal point can propose or end a sponsorship policy.',
  },
  'sponsorship.approvePolicy': {
    policyId: 'pol.sponsorship.approvePolicy.v1',
    roles: CUSTODIANS,
    refusal: 'Only a system admin or safeguarding focal point can approve a sponsorship policy.',
  },
  'sponsorship.prepareCard': {
    policyId: 'pol.sponsorship.prepareCard.v1',
    roles: DONOR_STAFF,
    refusal: 'Only leadership or records staff can prepare or withdraw a sponsorship card.',
  },
  'sponsorship.approveCard': {
    policyId: 'pol.sponsorship.approveCard.v1',
    roles: DONOR_STAFF,
    refusal: 'Only leadership or records staff can approve a sponsorship card.',
  },
  'chat.use': {
    policyId: 'pol.chat.use.v1',
    roles: CHAT_USERS,
    refusal: 'Your access does not include conversations.',
  },
  'chat.openRoom': {
    policyId: 'pol.chat.openRoom.v1',
    roles: CHAT_USERS.filter((role) => !ONLY_INVITED.includes(role)),
    refusal: 'Only staff can start a conversation.',
  },
  'chat.safeguard': {
    policyId: 'pol.chat.safeguard.v1',
    roles: ['System Admin', 'Safeguarding focal point'],
    refusal: 'Only a safeguarding custodian can handle reported conversations.',
  },
  'call.start': {
    policyId: 'pol.call.start.v1',
    roles: CHAT_USERS.filter((role) => !ONLY_INVITED.includes(role)),
    refusal: 'Only staff can start a call.',
  },
  'call.record': {
    policyId: 'pol.call.record.v1',
    roles: COMMITTEE_WORKERS,
    refusal: 'Only an officer of the board can agree to its recording.',
  },
  'settings.reset': {
    policyId: 'pol.settings.reset.v2',
    roles: ['System Admin', 'Technical operator'],
    refusal: 'Only a system admin or technical operator can reset demo data.',
  },
  'portal.preview': {
    policyId: 'pol.portal.preview.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Scholarship coordinator'],
    refusal: 'Only administrators or scholarship coordinators can preview another graduate portal.',
  },
  'mission.editPlannedCount': {
    policyId: 'pol.mission.editPlannedCount.v2',
    roles: ['System Admin', 'Mission coordinator', 'Retreat coordinator'],
    refusal: 'Only a mission or retreat coordinator can change a planned count.',
  },
  'mission.end': {
    policyId: 'pol.mission.end.v1',
    roles: ['System Admin', 'Leadership coordinator', 'Mission coordinator'],
    refusal: 'Only a mission or leadership coordinator can complete or cancel a mission trip.',
  },
  'allocation.approve': {
    policyId: 'pol.allocation.approve.v2',
    roles: ['System Admin', 'Mission coordinator'],
    refusal: 'Only a mission coordinator can approve an allocation.',
  },
  'allocation.withdrawApproval': {
    policyId: 'pol.allocation.withdrawApproval.v2',
    roles: ['System Admin', 'Mission coordinator'],
    refusal: 'Only a mission coordinator can withdraw an approval.',
  },
  'allocation.edit': {
    policyId: 'pol.allocation.edit.v1',
    roles: ['System Admin', 'Mission coordinator'],
    refusal: 'Only a mission coordinator can change an allocation.',
  },
  'allocation.disburse': {
    policyId: 'pol.allocation.disburse.v1',
    roles: FUND_KEEPERS,
    refusal: 'Only a leadership coordinator or system admin can pay out an allocation.',
  },
  'allocation.archive': {
    policyId: 'pol.allocation.archive.v2',
    roles: ['System Admin', 'Mission coordinator'],
    refusal: 'Only a mission coordinator can archive an allocation.',
  },
  'allocation.delete': {
    policyId: 'pol.allocation.delete.v2',
    roles: ['System Admin'],
    refusal: 'Only a system admin can permanently delete an archived allocation.',
  },
  'budget.edit': {
    policyId: 'pol.budget.edit.v2',
    roles: ['System Admin', 'Mission coordinator', 'Event coordinator'],
    refusal: 'Only an authorized coordinator can change event budgets or financial records.',
  },
  'budget.delete': {
    policyId: 'pol.budget.delete.v2',
    roles: ['System Admin'],
    refusal: 'Only a system admin can permanently delete an archived budget item.',
  },
  'finance.view': {
    policyId: 'pol.finance.view.v1',
    roles: ['System Admin', 'Leadership coordinator', 'Event coordinator', 'Mission coordinator', 'Retreat coordinator'],
    refusal: "Only event, mission, retreat or leadership coordinators can see an event's finances.",
  },
  'finance.pool.view': {
    policyId: 'pol.finance.pool.view.v1',
    roles: FUND_KEEPERS,
    refusal: 'Only a leadership coordinator or system admin can see fund pools.',
    requiresOrgScope: true,
  },
  'finance.pool.manage': {
    policyId: 'pol.finance.pool.manage.v1',
    roles: FUND_KEEPERS,
    refusal: 'Only a leadership coordinator or system admin can manage fund pools.',
    requiresOrgScope: true,
  },
  'finance.pool.withdrawRequest': {
    policyId: 'pol.finance.pool.withdrawRequest.v1',
    roles: FUND_KEEPERS,
    refusal: 'Only a leadership coordinator or system admin can ask for a withdrawal.',
    requiresOrgScope: true,
  },
  'finance.pool.withdrawApprove': {
    policyId: 'pol.finance.pool.withdrawApprove.v1',
    roles: FUND_KEEPERS,
    refusal: 'Only a leadership coordinator or system admin can decide a withdrawal.',
    requiresOrgScope: true,
  },
  'finance.ledger.view': {
    policyId: 'pol.finance.ledger.view.v1',
    roles: LEDGER_READERS,
    refusal: 'Only finance staff, leadership coordinators and US board liaisons can see the general ledger.',
    requiresOrgScope: true,
  },
  'finance.ledger.keep': {
    policyId: 'pol.finance.ledger.keep.v1',
    roles: ['Finance officer', 'Leadership coordinator'],
    refusal: 'Only a finance officer or leadership coordinator can prepare entries and close fiscal periods.',
    requiresOrgScope: true,
  },
  'finance.ledger.approve': {
    policyId: 'pol.finance.ledger.approve.v1',
    roles: ['Finance approver', 'Leadership coordinator'],
    refusal: 'Only a finance approver or leadership coordinator can approve entries and closed fiscal periods.',
    requiresOrgScope: true,
  },
  'export.request': {
    policyId: 'pol.export.request.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator'],
    refusal: 'Your role does not include export permission.',
  },
  'export.approve': {
    policyId: 'pol.export.approve.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward'],
    refusal: 'Only a system admin, leadership coordinator or records steward can approve an export.',
  },
  'publication.prepare': {
    policyId: 'pol.publication.prepare.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Content editor'],
    refusal: 'Only leadership, records or content editing staff can prepare public figures.',
    requiresOrgScope: true,
  },
  'publication.publish': {
    policyId: 'pol.publication.publish.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Content approver'],
    refusal: 'Only a system admin, leadership coordinator or content approver can publish figures.',
    requiresOrgScope: true,
  },
  'scholarship.view': {
    policyId: 'pol.scholarship.view.v1',
    roles: [
      'System Admin',
      'Leadership coordinator',
      'Records steward',
      'Scholarship coordinator',
      'Scholarship reviewer',
      'Scholarship approver',
    ],
    refusal: 'Only authorized programme staff and assigned reviewers can view scholarship applications.',
    serverRequiresOrgScope: true,
  },
  'scholarship.manage': {
    policyId: 'pol.scholarship.manage.v2',
    roles: ['System Admin', 'Leadership coordinator', 'Scholarship coordinator'],
    refusal: 'Only a scholarship or leadership coordinator can assign reviewers or manage awards.',
  },
  'scholarship.recommend': {
    policyId: 'pol.scholarship.recommend.v2',
    roles: ['System Admin', 'Scholarship reviewer', 'Scholarship coordinator', 'Scholarship approver'],
    refusal: 'Only an assigned scholarship reviewer or coordinator can record a recommendation.',
  },
  'scholarship.decide': {
    policyId: 'pol.scholarship.decide.v2',
    roles: ['System Admin', 'Scholarship approver'],
    refusal: 'Only a scholarship approver can finalize a decision.',
  },
  'scholarship.reconsider': {
    policyId: 'pol.scholarship.reconsider.v2',
    roles: ['System Admin', 'Scholarship approver'],
    refusal: 'Only a scholarship approver can reopen a decided application.',
  },
  'survey.view': {
    policyId: 'pol.survey.view.v1',
    roles: ['System Admin', 'Leadership coordinator', 'Records steward', 'Scholarship coordinator', 'Mentor or survey coordinator'],
    refusal: 'Only authorized programme or mentoring staff can see survey answers.',
  },
  'survey.manage': {
    policyId: 'pol.survey.manage.v1',
    roles: ['System Admin', 'Leadership coordinator', 'Scholarship coordinator', 'Mentor or survey coordinator'],
    refusal: 'Only authorized programme or mentoring staff can assign surveys.',
  },
  'portal.survey.submit': {
    policyId: 'pol.portal.survey.submit.v1',
    roles: SELF_SERVICE_ROLES,
    refusal: 'Only the graduate who owns this survey can submit answers.',
    ownerOnly: true,
  },
  'portal.transcript.upload': {
    policyId: 'pol.portal.transcript.upload.v1',
    roles: SELF_SERVICE_ROLES,
    refusal: 'Only the graduate who owns this profile can upload a transcript.',
    ownerOnly: true,
  },
  'portal.message.manage': {
    policyId: 'pol.portal.message.manage.v1',
    roles: SELF_SERVICE_ROLES,
    refusal: 'Only the owner of this inbox can change its messages.',
    ownerOnly: true,
  },
  'portal.application.manage': {
    policyId: 'pol.portal.application.manage.v1',
    roles: SELF_SERVICE_ROLES,
    refusal: 'Only the graduate who owns this application can start, change or send it.',
    ownerOnly: true,
  },
}

const GRANT_EXPIRED_REFUSAL = 'Your access grant has expired. Request a renewal to continue.'

const SIGNED_OUT_REFUSAL = 'Sign in to continue.'

/** Only an explicit `authenticated: false` denies, so plain role fixtures without the flag keep working. */
function isSignedOut(actor: Pick<Actor, 'authenticated'>): boolean {
  return actor.authenticated === false
}

/** For paths that skip role policy, such as a graduate acting on their own records. */
export function assertGrantLive(actor: Pick<Actor, 'grantExpiresAt' | 'authenticated'>, now: Date = new Date()): void {
  if (isSignedOut(actor)) throw new UserFacingError(SIGNED_OUT_REFUSAL)
  if (!grantIsLive(actor.grantExpiresAt, now)) throw new UserFacingError(GRANT_EXPIRED_REFUSAL)
}

/** True when the ISO timestamp is missing; false when it is unparseable or not after `now`. */
export function grantIsLive(grantExpiresAt: string | null | undefined, now: Date = new Date()): boolean {
  if (grantExpiresAt === undefined || grantExpiresAt === null) return true
  const expiresAt = Date.parse(grantExpiresAt)
  return !Number.isNaN(expiresAt) && expiresAt > now.getTime()
}

const SECTION_ROLES: Record<string, readonly string[] | 'ALL_STAFF' | 'EVERYONE'> = {
  Dashboard: 'ALL_STAFF',
  Beneficiaries: [
    'System Admin',
    'Leadership coordinator',
    'Records steward',
    'Scholarship coordinator',
    'Scholarship reviewer',
    'Scholarship approver',
    'Mentor or survey coordinator',
    'Safeguarding focal point',
  ],
  Education: [
    'System Admin',
    'Leadership coordinator',
    'Records steward',
    'Scholarship coordinator',
    'Scholarship reviewer',
    'Scholarship approver',
    'School liaison',
  ],
  Events: [
    'System Admin',
    'Leadership coordinator',
    'Event coordinator',
    'Mission coordinator',
    'Retreat coordinator',
    'US board liaison',
    'Selected graduate facilitator',
    'Mission team member',
    // They decide on the safeguarding of a mission plan, so they have to be able to read it
    'Safeguarding focal point',
  ],
  Finance: LEDGER_READERS,
  Team: [
    'System Admin',
    'Leadership coordinator',
    'Event coordinator',
    'Mission coordinator',
    'Retreat coordinator',
    'Access administrator',
  ],
  Schools: [
    'System Admin',
    'Leadership coordinator',
    'Records steward',
    'School liaison',
    'School representative',
  ],
  Reports: [
    'System Admin',
    'Leadership coordinator',
    'Records steward',
    'Scholarship coordinator',
    'Scholarship approver',
    'Content editor',
    'Content approver',
    'US board liaison',
  ],
  'Users & Roles': [
    'System Admin',
    'Access administrator',
    'Technical operator',
    'Leadership coordinator',
  ],
  Committees: [...ACCESS_ADMINS, 'Leadership coordinator', 'Safeguarding focal point', ...COMMITTEE_ROLES, 'External guest'],
  Donors: [...DONOR_STAFF, 'Safeguarding focal point'],
  'Donor portal': ['Donor partner'],
  // Same people as the self-service actions: whoever opens My portal is who may act in it
  'My portal': SELF_SERVICE_ROLES,
  Conversations: CHAT_USERS,
  Settings: 'EVERYONE',
}

/** Single source of truth for navigation section visibility across Sidebar, SectionTabs, and GlobalSearch. */
export function canAccessSection(actor: Actor, sectionLabel: string): boolean {
  if (isSignedOut(actor)) return false
  if (!grantIsLive(actor.grantExpiresAt)) return false
  // Conversations live on the server only, and are for people inside and outside the office alike
  if (sectionLabel === 'Conversations') return isServerApiMode && can(actor, 'chat.use')
  if (actor.role === 'System Admin') return true
  if (actor.role === 'Graduate') return sectionLabel === 'My portal' || sectionLabel === 'Settings'
  if (actor.role === 'School representative') return sectionLabel === 'Schools' || sectionLabel === 'Settings'
  if (!Object.prototype.hasOwnProperty.call(SECTION_ROLES, sectionLabel)) return false
  const allowed = SECTION_ROLES[sectionLabel]
  if (!allowed) return false
  if (allowed === 'EVERYONE') return (roleNames as readonly string[]).includes(actor.role)
  if (allowed === 'ALL_STAFF') return (roleNames as readonly string[]).includes(actor.role) && !OUTSIDE_THE_OFFICE.includes(actor.role)
  return allowed.includes(actor.role)
}

const EDUCATION_EDIT_RE = /^\/education\/[^/]+\/edit$/
const EDUCATION_RECORD_RE = /^\/education\/[^/]+\/(?:upload-report-card|observations\/new)$/

/** Fine-grained page visibility for sub-tabs and action-gated routes inside a permitted section. */
export function canAccessPage(actor: Actor, sectionLabel: string, href: string): boolean {
  if (isSignedOut(actor)) return false
  if (!grantIsLive(actor.grantExpiresAt)) return false
  if (!canAccessSection(actor, sectionLabel)) return false
  const path = normalizeRoutePathname(href)
  if (path === '/scholarships') return can(actor, 'scholarship.view')
  // The demo has no surveys to manage
  if (path === '/surveys' || path.startsWith('/surveys/')) return isServerApiMode && can(actor, 'survey.view')
  if (path === '/fund-pools') return can(actor, 'finance.pool.view')
  // The demo keeps no exchange rates and no general ledger
  if (path === '/currency-exchange') return isServerApiMode && can(actor, 'finance.pool.view')
  if (path === '/ledger') return isServerApiMode && can(actor, 'finance.ledger.view')
  // Committees, coming of age and donors live on the server only; the demo has no records of them
  if (sectionLabel === 'Committees') return isServerApiMode
  if (path === '/sponsorship-policies') return isServerApiMode && can(actor, 'sponsorship.viewPolicy')
  if (sectionLabel === 'Donors') return isServerApiMode && can(actor, 'donor.view')
  if (sectionLabel === 'Donor portal') return isServerApiMode && can(actor, 'donor.viewPortal')
  if (path === '/my/sponsors') return isServerApiMode && can(actor, 'portal.sponsorshipConsent')
  if (path === '/chat/reports' || path.startsWith('/chat/reports/')) return can(actor, 'chat.safeguard')
  if (path === '/majority-transitions') return isServerApiMode && can(actor, 'majority.view')
  if (path === '/merge-requests') return isServerApiMode && can(actor, 'beneficiary.edit')
  if (path === '/exports' || path.startsWith('/exports/')) return can(actor, 'export.request')
  // The demo page holds notices for every member of staff; the server's holds conversations with graduates
  if (path === '/messages' && isServerApiMode) return can(actor, 'thread.view')
  if (path === '/family/note' || path === '/family/member-note') return can(actor, 'beneficiary.note')
  if (path === '/family/member/new' || path === '/family/member/edit' || path === '/education/new' || EDUCATION_EDIT_RE.test(path)) {
    return can(actor, 'beneficiary.edit')
  }
  if (EDUCATION_RECORD_RE.test(path)) return can(actor, 'education.record')
  return true
}

function hasOrgScope(scopes: readonly DutyScope[]): boolean {
  return scopes.some((s) => s.kind === 'ORGANIZATION')
}

function scopeMatches(scopes: readonly DutyScope[], required: DutyScope): boolean {
  if (hasOrgScope(scopes)) return true
  if (required.kind === 'ORGANIZATION') return false
  if (required.kind === 'EVENT') {
    const requiredId = required.eventId.trim()
    if (!requiredId) return false
    return scopes.some((s) => s.kind === 'EVENT' && s.eventId.trim() === requiredId)
  }
  const requiredSchool = required.schoolName.trim()
  if (!requiredSchool) return false
  return scopes.some((s) => s.kind === 'SCHOOL' && s.schoolName.trim() === requiredSchool)
}

/** True when the actor has organization scope (sees every school and event). */
export function actorHasOrgScope(actor: Actor): boolean {
  return hasOrgScope(actor.scope ?? [])
}

/**
 * Record-level school scope, independent of which navigation sections the role can open:
 * organization scope covers every school, otherwise the school must be one of the actor's SCHOOL scopes.
 */
export function isSchoolInActorScope(actor: Actor, schoolName: string): boolean {
  return scopeMatches(actor.scope ?? [], { kind: 'SCHOOL', schoolName })
}

/**
 * Evaluates least-privilege authorization combining RBAC (role), ABAC (expiry,
 * sensitivity tier, conflict recusal, separation of duties), and ReBAC (scope/ownership).
 * Note: UI evaluation is for user experience only; the server enforces the
 * authoritative boundary on every server request.
 */
export function evaluatePolicy(
  actor: Actor,
  action: Action,
  context?: AuthorizationContext,
): PolicyDecision {
  const rule = Object.prototype.hasOwnProperty.call(rules, action) ? rules[action] : undefined
  if (!rule) {
    return { allowed: false, policyId: 'pol.deny.unknown-action', refusal: 'This action is not permitted.' }
  }

  if (isSignedOut(actor)) {
    return { allowed: false, policyId: `${rule.policyId}:unauthenticated`, refusal: SIGNED_OUT_REFUSAL }
  }

  const now = context?.now ?? new Date()
  if (!grantIsLive(context?.grantExpiresAt, now) || !grantIsLive(actor.grantExpiresAt, now)) {
    return { allowed: false, policyId: `${rule.policyId}:grant-expired`, refusal: GRANT_EXPIRED_REFUSAL }
  }

  if (!rule.roles.includes(actor.role)) {
    return { allowed: false, policyId: `${rule.policyId}:role-denied`, refusal: rule.refusal }
  }

  if (context?.conflictedMemberIds?.length) {
    if (!actor.memberId || context.conflictedMemberIds.includes(actor.memberId)) {
      return {
        allowed: false,
        policyId: `${rule.policyId}:conflict-recusal`,
        refusal: 'You are recused from this record due to a declared conflict of interest.',
      }
    }
  }

  if (context?.disallowActorIds?.length) {
    if (!actor.memberId || context.disallowActorIds.includes(actor.memberId)) {
      return {
        allowed: false,
        policyId: `${rule.policyId}:separation-of-duties`,
        refusal: 'Separation of duties prevents you from acting on a record you authored or requested.',
      }
    }
  }

  if (
    context?.sensitivity === 'safeguarding' &&
    context.hasSafeguardingGrant !== true &&
    actor.role !== 'Safeguarding focal point'
  ) {
    return {
      allowed: false,
      policyId: `${rule.policyId}:safeguarding-denied`,
      refusal: 'This safeguarding record requires an active safeguarding grant.',
    }
  }

  const actorScope = actor.scope ?? []

  if ((rule.requiresOrgScope || (isServerApiMode && rule.serverRequiresOrgScope)) && !hasOrgScope(actorScope)) {
    return {
      allowed: false,
      policyId: `${rule.policyId}:out-of-scope`,
      refusal: 'This action needs organization-wide access.',
    }
  }

  if (context?.requiredScope && !scopeMatches(actorScope, context.requiredScope)) {
    return {
      allowed: false,
      policyId: `${rule.policyId}:out-of-scope`,
      refusal: 'Your access does not cover this record. If you need it, ask an access administrator.',
    }
  }

  if (rule.ownerOnly) {
    const owner = context?.ownerMemberId?.trim() ?? ''
    if (!owner || !actor.memberId || actor.memberId !== owner) {
      return {
        allowed: false,
        policyId: `${rule.policyId}:owner-mismatch`,
        refusal: rule.refusal,
      }
    }
  } else if (context?.ownerMemberId && !hasOrgScope(actorScope)) {
    if (!actor.memberId || actor.memberId !== context.ownerMemberId) {
      return {
        allowed: false,
        policyId: `${rule.policyId}:owner-mismatch`,
        refusal: 'You can only perform this action on your own record.',
      }
    }
  }

  return { allowed: true, policyId: rule.policyId, refusal: null }
}

export const can = (actor: Actor, action: Action, context?: AuthorizationContext) =>
  evaluatePolicy(actor, action, context).allowed

export const refusal = (actor: Actor, action: Action, context?: AuthorizationContext) =>
  evaluatePolicy(actor, action, context).refusal

export function assertAllowed(actor: Actor, action: Action, context?: AuthorizationContext) {
  const decision = evaluatePolicy(actor, action, context)
  if (!decision.allowed) throw new UserFacingError(decision.refusal ?? 'Action not permitted.')
}

export function rolesForAction(action: Action): readonly string[] {
  return Object.prototype.hasOwnProperty.call(rules, action) ? rules[action].roles : []
}

/** Single source of truth for route-level `<RequireRole>` guards, staying in lockstep with `canAccessSection`. */
export function rolesForSection(sectionLabel: string): readonly string[] {
  if (!Object.prototype.hasOwnProperty.call(SECTION_ROLES, sectionLabel)) return []
  const allowed = SECTION_ROLES[sectionLabel]
  if (!allowed) return []
  if (allowed === 'ALL_STAFF' || allowed === 'EVERYONE') {
    return roleNames.filter((role) => canAccessSection({ role }, sectionLabel))
  }
  return allowed
}
