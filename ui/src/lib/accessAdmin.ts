import { apiBaseUrl, isServerApiMode, recordFetch } from './apiClient'
import { authApi } from './authApi'
import { asRecord, failure, HIDDEN_CHARACTERS, isAccountId, isOk, items, json, str, text } from './authHttp'
import { partsOfIso } from './dates'
import { StepUpRequiredError, UserFacingError } from './errors'
import { newIdempotencyKey } from './idempotency'
import { assertAllowed, can, type Action } from './permissions'
import { roleNames } from './roleDefinitions'
import { isRetreatKind, SCOPE_KIND_LABELS, SCOPE_KINDS, type ScopeKind } from './scopeKinds'
import { signedInUser } from './session'

export { isRetreatKind, SCOPE_KIND_LABELS, SCOPE_KINDS, scopeLabel, type ScopeKind } from './scopeKinds'

/** Kinds an administrator may register; the organization itself is never registered. */
export const REGISTRABLE_KINDS = ['EVENT', 'SCHOOL', 'RETREAT_DAY', 'RETREAT_SESSION', 'GRADUATE', 'COMMITTEE', 'DONOR_PARTNER'] as const satisfies readonly ScopeKind[]
export type RegistrableKind = (typeof REGISTRABLE_KINDS)[number]

export const SENSITIVITY_TIERS = ['standard', 'restricted', 'safeguarding'] as const
export type SensitivityTier = (typeof SENSITIVITY_TIERS)[number]
export const SENSITIVITY_LABELS: Record<SensitivityTier, string> = { standard: 'Standard', restricted: 'Restricted', safeguarding: 'Safeguarding' }

/** Roles that put a session on the privileged limits; only a System Admin assigns them. */
export const PRIVILEGED_ROLES: readonly string[] = ['System Admin', 'Access administrator', 'Technical operator', 'Safeguarding focal point']
/** Holders act for one school, graduate, committee or donor, never across the organization. */
export const NO_ORGANIZATION_ROLES: readonly string[] = ['Graduate', 'School representative', 'External guest', 'Committee observer', 'Guardian proxy', 'Donor partner']
/** Roles that mean something in one kind of place only. */
const ONLY_KIND: Readonly<Record<string, ScopeKind>> = { 'Donor partner': 'DONOR_PARTNER' }
/** Where these roles are usually given. The whole organization is never suggested: whoever gives that much chooses it. */
const USUAL_KIND: Readonly<Record<string, ScopeKind>> = {
  ...ONLY_KIND,
  Graduate: 'GRADUATE',
  'Guardian proxy': 'GRADUATE',
  'School representative': 'SCHOOL',
  'Committee member': 'COMMITTEE',
  'Committee observer': 'COMMITTEE',
  'External guest': 'COMMITTEE',
}

const ONE_PLACE: Readonly<Record<string, string>> = {
  Graduate: 'graduate',
  'Guardian proxy': 'graduate',
  'Committee observer': 'committee',
  'External guest': 'committee',
  'Donor partner': 'donor partner',
}

export const kindsForRole = (role: string): readonly ScopeKind[] =>
  ONLY_KIND[role] ? [ONLY_KIND[role]] : SCOPE_KINDS.filter((kind) => kind !== 'ORGANIZATION' || !NO_ORGANIZATION_ROLES.includes(role))

/** The place to show after another role was chosen. A place that was already picked stays, unless the role cannot have it. */
export function placeForRole(role: string, chosen: ScopeChoice): ScopeChoice {
  if (chosen.kind === 'ORGANIZATION' ? kindsForRole(role).includes('ORGANIZATION') : chosen.scopeId && kindsForRole(role).includes(chosen.kind)) return chosen
  const kind = USUAL_KIND[role] ?? 'EVENT'
  return kind === chosen.kind ? chosen : { kind, scopeId: null, parentId: null, includeDescendants: false }
}

export const PAGE_SIZE = 50
export const MIN_SEARCH_LETTERS = 3
export const MAX_ACCOUNTS_FOUND = 20
export const MIN_REASON = 3
export const MAX_REASON = 1000
export const MAX_SCOPE_NAME = 128
export const DEFAULT_INVITATION_HOURS = 48
export const MAX_INVITATION_HOURS = 336

export interface RegisteredScope {
  id: string
  kind: ScopeKind
  name: string
  parentId: string | null
  parentName: string
  createdAt: string
}

/** Where a grant or invitation applies. Every kind but the organization names a registered scope. */
export interface ScopeChoice {
  kind: ScopeKind
  scopeId: string | null
  includeDescendants: boolean
  /** The event a retreat is picked under; the form's own state, never sent. */
  parentId?: string | null
}

interface ScopedAccess {
  scopeType: ScopeKind
  scopeId: string | null
  scopeRef: string
  includeDescendants: boolean
  parentEventId: string | null
  parentEventRef: string
  sensitivityTier: SensitivityTier
}

export interface RoleGrant extends ScopedAccess {
  id: string
  userId: string
  userName: string
  /** Null for a reader who may see only the name. */
  userEmail: string | null
  role: string
  hasSafeguardingGrant: boolean
  validFrom: string
  validUntil: string | null
  approvedById: string | null
  revokedAt: string | null
  createdAt: string
}

export interface FoundAccount {
  id: string
  name: string
  email: string
  isOpen: boolean
}

export interface Invitation extends ScopedAccess {
  id: string
  email: string
  intendedRole: string
  invitedById: string | null
  createdAt: string
  expiresAt: string
  consumedAt: string | null
  revokedAt: string | null
  emailState: EmailState | null
}

/** Whether the mail with the link went out. `unknown`: it was handed over, and no answer came. */
export type EmailState = 'waiting' | 'sent' | 'not_sent' | 'unknown'

export const EMAIL_STATES: Record<EmailState, { text: string; needsAction: boolean }> = {
  waiting: { text: 'The email is waiting to go out.', needsAction: false },
  sent: { text: 'Email sent.', needsAction: false },
  not_sent: { text: 'The email could not be sent. Revoke this invitation and send a new one.', needsAction: true },
  unknown: { text: 'It is not certain that the email arrived. Ask the person, or revoke this invitation and send a new one.', needsAction: true },
}

const isEmailState = (value: string): value is EmailState => Object.hasOwn(EMAIL_STATES, value)

export interface GrantInput {
  userId: string
  role: string
  scope: ScopeChoice
  sensitivityTier: SensitivityTier
  hasSafeguardingGrant: boolean
  /** Last day the grant is live (YYYY-MM-DD), or empty for no end date. */
  validUntilDate: string
  reason: string
}

export interface InvitationInput {
  email: string
  role: string
  scope: ScopeChoice
  sensitivityTier: SensitivityTier
  expiresInHours: number
  reason: string
}

export interface Page<T> {
  rows: T[]
  /** The server sends no total; a full page means there may be another. */
  hasMore: boolean
}

const EMAIL_RE = /^[^@\s]+@[^@\s]+$/

export { isAccountId }

const textProblem = (value: string, what: string, min: number, max: number): string | null => {
  const clean = value.trim()
  if (clean.length < min) return `Enter ${what} (at least ${min} characters).`
  if (clean.length > max) return `Keep ${what} to ${max} characters or fewer.`
  if (HIDDEN_CHARACTERS.test(value)) return `Remove hidden or formatting characters from ${what}.`
  return null
}

export const accountSearchProblem = (search: string): string | null =>
  (search.match(/\p{L}/gu)?.length ?? 0) < MIN_SEARCH_LETTERS ? `Type at least ${MIN_SEARCH_LETTERS} letters of the name or email.` : null

export const reasonProblem = (reason: string) => textProblem(reason, 'a reason', MIN_REASON, MAX_REASON)

export function scopeProblem(role: string, scope: ScopeChoice): string | null {
  if (scope.kind === 'ORGANIZATION') {
    if (!NO_ORGANIZATION_ROLES.includes(role)) return null
    return `${/^[AEIOU]/.test(role) ? 'An' : 'A'} ${role} acts for one ${ONE_PLACE[role] ?? 'school or event'}, never the whole organization.`
  }
  if (!scope.scopeId) return `Choose the ${SCOPE_KIND_LABELS[scope.kind].toLowerCase()} this applies to.`
  return null
}

const roleProblem = (role: string): string | null => {
  if (!roleNames.includes(role as (typeof roleNames)[number])) return 'Choose a role.'
  if (PRIVILEGED_ROLES.includes(role) && !can(signedInUser, 'access.grantPrivileged', { grantExpiresAt: signedInUser.grantExpiresAt })) {
    return 'Only a system admin can assign a privileged role.'
  }
  return null
}

/** The grant ends at the close of that day in the organization's time zone, which keeps a fixed offset all year. */
export const endOfOrgDay = (isoDate: string): string => `${isoDate}T23:59:59+03:00`

export function grantProblem(input: GrantInput, now: Date = new Date()): string | null {
  if (!input.userId) return 'Say who receives the role.'
  if (!isAccountId(input.userId)) return 'Enter the whole account id of the person.'
  const until = input.validUntilDate.trim()
  if (until) {
    if (!partsOfIso(until)) return 'Enter a valid end date.'
    if (Date.parse(endOfOrgDay(until)) <= now.getTime()) return 'Choose an end date that has not passed.'
  }
  return roleProblem(input.role) ?? scopeProblem(input.role, input.scope) ?? reasonProblem(input.reason)
}

export function invitationProblem(input: InvitationInput): string | null {
  const email = input.email.trim()
  if (email.length < 3 || email.length > 254 || !EMAIL_RE.test(email)) return 'Enter a valid email address.'
  if (!Number.isInteger(input.expiresInHours) || input.expiresInHours < 1 || input.expiresInHours > MAX_INVITATION_HOURS) {
    return `The link can last from 1 to ${MAX_INVITATION_HOURS} hours.`
  }
  return roleProblem(input.role) ?? scopeProblem(input.role, input.scope) ?? reasonProblem(input.reason)
}

/** A graduate's scope is named by the code of their record, so the registry holds nobody's name. */
export const isGraduateKind = (kind: ScopeKind) => kind === 'GRADUATE'

export function scopeNameProblem(kind: RegistrableKind, name: string, parentId: string | null): string | null {
  if (isRetreatKind(kind) && !parentId) return 'Choose the event this retreat belongs to.'
  return textProblem(name, isGraduateKind(kind) ? 'their beneficiary code' : 'a name', 1, MAX_SCOPE_NAME)
}

// The server names every kind of scope, sensitivity tier and role in its own enums; anything else is refused here
const kindOf = (value: unknown): ScopeKind => {
  const kind = str(value)
  if (!kind || !(SCOPE_KINDS as readonly string[]).includes(kind)) throw new UserFacingError('The server returned a scope this app cannot read.')
  return kind as ScopeKind
}
const tierOf = (value: unknown): SensitivityTier => {
  const tier = str(value) ?? 'standard'
  return (SENSITIVITY_TIERS as readonly string[]).includes(tier) ? (tier as SensitivityTier) : 'restricted'
}
const idOf = (value: unknown, what: string): string => {
  const id = str(value)
  if (!id) throw new UserFacingError(`The server returned ${what} without an id.`)
  return id
}
const optional = (value: unknown): string | null => str(value)

export function toScope(raw: unknown): RegisteredScope {
  const r = asRecord(raw)
  return { id: idOf(r.id, 'a scope'), kind: kindOf(r.kind), name: text(r.name), parentId: optional(r.parent_id), parentName: text(r.parent_name), createdAt: text(r.created_at) }
}

const scopedAccess = (r: Record<string, unknown>): ScopedAccess => ({
  scopeType: kindOf(r.scope_type),
  scopeId: optional(r.scope_id),
  scopeRef: text(r.scope_ref),
  includeDescendants: r.include_descendants === true,
  parentEventId: optional(r.parent_event_id),
  parentEventRef: text(r.parent_event_ref),
  sensitivityTier: tierOf(r.sensitivity_tier),
})

export function toFoundAccount(raw: unknown): FoundAccount {
  const r = asRecord(raw)
  return { id: idOf(r.id, 'an account'), name: text(r.name), email: text(r.email), isOpen: r.is_open === true }
}

/** Invented people for the sample copy. */
const SAMPLE_ACCOUNTS: readonly FoundAccount[] = ['Grace Wanjiku', 'Daniel Otieno', 'Samuel Kiptoo', 'Esther Mwangi'].map((name, i) => ({
  id: `00000000-0000-4000-9000-${String(i + 1).padStart(12, '0')}`,
  name,
  email: `${name.toLowerCase().replace(' ', '.')}@example.org`,
  isOpen: true,
}))

export function toGrant(raw: unknown): RoleGrant {
  const r = asRecord(raw)
  return {
    ...scopedAccess(r),
    id: idOf(r.id, 'a grant'),
    userId: text(r.user_id),
    userName: text(r.user_name),
    userEmail: optional(r.user_email),
    role: text(r.role),
    hasSafeguardingGrant: r.has_safeguarding_grant === true,
    validFrom: text(r.valid_from),
    validUntil: optional(r.valid_until),
    approvedById: optional(r.approved_by_id),
    revokedAt: optional(r.revoked_at),
    createdAt: text(r.created_at),
  }
}

export function toInvitation(raw: unknown): Invitation {
  const r = asRecord(raw)
  const emailState = text(r.email_state)
  return {
    ...scopedAccess(r),
    id: idOf(r.id, 'an invitation'),
    email: text(r.email),
    intendedRole: text(r.intended_role),
    invitedById: optional(r.invited_by_id),
    createdAt: text(r.created_at),
    expiresAt: text(r.expires_at),
    consumedAt: optional(r.consumed_at),
    revokedAt: optional(r.revoked_at),
    emailState: isEmailState(emailState) ? emailState : null,
  }
}

export type GrantState = 'live' | 'scheduled' | 'expired' | 'revoked'
export function grantState(grant: Pick<RoleGrant, 'revokedAt' | 'validFrom' | 'validUntil'>, now: Date = new Date()): GrantState {
  if (grant.revokedAt) return 'revoked'
  const at = now.getTime()
  if (grant.validUntil && Date.parse(grant.validUntil) <= at) return 'expired'
  if (grant.validFrom && Date.parse(grant.validFrom) > at) return 'scheduled'
  return 'live'
}

export type InvitationState = 'open' | 'accepted' | 'expired' | 'revoked'
export function invitationState(invitation: Pick<Invitation, 'revokedAt' | 'consumedAt' | 'expiresAt'>, now: Date = new Date()): InvitationState {
  if (invitation.revokedAt) return 'revoked'
  if (invitation.consumedAt) return 'accepted'
  if (invitation.expiresAt && Date.parse(invitation.expiresAt) <= now.getTime()) return 'expired'
  return 'open'
}

/** Known only as far as the newest invitations tell, so it can miss an older one and is a hint, not a rule. */
export const isInvitedAlready = (rows: readonly Invitation[], draft: Pick<InvitationInput, 'email' | 'role'>, now?: Date) =>
  rows.some((row) => invitationState(row, now) === 'open' && row.intendedRole === draft.role && row.email.toLowerCase() === draft.email.trim().toLowerCase())

const scopeBody = (scope: ScopeChoice) =>
  scope.kind === 'ORGANIZATION'
    ? { scope_type: 'ORGANIZATION', scope_id: null, scope_ref: '', include_descendants: false }
    : { scope_type: scope.kind, scope_id: scope.scopeId, scope_ref: '', include_descendants: scope.kind === 'EVENT' && scope.includeDescendants }

const duplicateName = (kind: RegistrableKind) => {
  const label = SCOPE_KIND_LABELS[kind].toLowerCase()
  return `There is already ${/^[aeiou]/.test(label) ? 'an' : 'a'} ${label} with that ${isGraduateKind(kind) ? 'code' : 'name'}.`
}

const ALREADY_CHANGED = 'Someone has already changed this. The list has been refreshed.'

export interface AccessAdminOptions {
  apiMode: boolean
  baseUrl: string
  /** Whether a recent step-up check is open; the demo enforces it as the server does. */
  hasRecentStepUp?: () => boolean
  now?: () => number
}

export function createAccessAdminApi({ apiMode, baseUrl, hasRecentStepUp = () => true, now = Date.now }: AccessAdminOptions) {
  const call = (path: string, init?: RequestInit) => recordFetch(baseUrl, path, init)
  const allow = (action: Action) => assertAllowed(signedInUser, action, { grantExpiresAt: signedInUser.grantExpiresAt })
  const mockStepUp = () => {
    if (!hasRecentStepUp()) throw new StepUpRequiredError()
  }
  const iso = () => new Date(now()).toISOString()
  let seq = 0
  const mockId = () => {
    seq += 1
    return `00000000-0000-4000-8000-${String(seq).padStart(12, '0')}`
  }
  let mockScopes: RegisteredScope[] = []
  let mockGrants: RoleGrant[] = []
  let mockInvitations: Invitation[] = []

  const page = <T,>(rows: T[], offset: number): Page<T> => ({ rows: rows.slice(offset, offset + PAGE_SIZE), hasMore: rows.length > offset + PAGE_SIZE })
  const query = (params: Record<string, string | number | null | undefined>) => {
    const search = new URLSearchParams()
    for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== '') search.set(k, String(v))
    return search.toString()
  }
  const mockAccess = (scope: ScopeChoice, tier: SensitivityTier): ScopedAccess => {
    const registered = scope.scopeId ? mockScopes.find((s) => s.id === scope.scopeId) : undefined
    if (scope.kind !== 'ORGANIZATION' && (!registered || registered.kind !== scope.kind)) throw new UserFacingError('Choose a registered scope of that kind.')
    const body = scopeBody(scope)
    return {
      scopeType: scope.kind,
      scopeId: registered?.id ?? null,
      scopeRef: registered?.name ?? '',
      includeDescendants: body.include_descendants,
      parentEventId: registered && isRetreatKind(registered.kind) ? registered.parentId : null,
      parentEventRef: registered && isRetreatKind(registered.kind) ? registered.parentName : '',
      sensitivityTier: tier,
    }
  }

  return {
    /** One page of registered scopes, sorted by kind then name as the server sorts them. */
    async listScopes(filter: { kind?: ScopeKind; parentId?: string | null; offset?: number } = {}): Promise<Page<RegisteredScope>> {
      allow('access.roster')
      const offset = filter.offset ?? 0
      if (!apiMode) {
        const rows = mockScopes
          .filter((s) => (!filter.kind || s.kind === filter.kind) && (!filter.parentId || s.parentId === filter.parentId))
          .sort((a, b) => a.kind.localeCompare(b.kind) || a.name.localeCompare(b.name, undefined, { sensitivity: 'base' }))
        return page(rows, offset)
      }
      const res = await call(`/scopes?${query({ kind: filter.kind, parent_id: filter.parentId, offset, limit: PAGE_SIZE })}`)
      if (!isOk(res)) throw failure(res, 'Events, schools and retreats could not be loaded.')
      const rows = items(res.body).map(toScope)
      return { rows, hasMore: rows.length === PAGE_SIZE }
    },

    async registerScope(kind: RegistrableKind, name: string, parentId: string | null, idempotencyKey: string = newIdempotencyKey()): Promise<RegisteredScope> {
      allow('access.manageScopes')
      const parent = isRetreatKind(kind) ? parentId : null
      const problem = scopeNameProblem(kind, name, parent)
      if (problem) throw new UserFacingError(problem)
      const clean = name.trim().replace(/\s+/g, ' ')
      if (!apiMode) {
        mockStepUp()
        const parentScope = parent ? mockScopes.find((s) => s.id === parent && s.kind === 'EVENT') : undefined
        if (parent && !parentScope) throw new UserFacingError('Choose the event this retreat belongs to.')
        const taken = mockScopes.some((s) => s.kind === kind && s.parentId === parent && s.name.toLowerCase() === clean.toLowerCase())
        if (taken) throw new UserFacingError(duplicateName(kind))
        const created: RegisteredScope = { id: mockId(), kind, name: clean, parentId: parent, parentName: parentScope?.name ?? '', createdAt: iso() }
        mockScopes = [...mockScopes, created]
        return { ...created }
      }
      const res = await call('/scopes', json('POST', { kind, name: clean, parent_id: parent }, idempotencyKey))
      if (res.status === 409) throw new UserFacingError(duplicateName(kind))
      if (!isOk(res)) throw failure(res, 'The scope could not be registered.')
      return toScope(res.body)
    },

    async listGrants(filter: { userId?: string; offset?: number } = {}): Promise<Page<RoleGrant>> {
      allow('access.roster')
      const offset = filter.offset ?? 0
      const userId = filter.userId?.trim() ?? ''
      if (userId && !isAccountId(userId)) throw new UserFacingError('Enter a full account id to filter by person.')
      if (!apiMode) return page(mockGrants.filter((g) => !userId || g.userId === userId).slice().reverse(), offset)
      const res = await call(`/grants?${query({ user_id: userId, offset, limit: PAGE_SIZE })}`)
      if (!isOk(res)) throw failure(res, 'Grants could not be loaded.')
      const rows = items(res.body).map(toGrant)
      return { rows, hasMore: rows.length === PAGE_SIZE }
    },

    /** Accounts whose name contains the text, or whose address begins with it. */
    async findAccounts(search: string): Promise<FoundAccount[]> {
      allow('access.grant')
      const problem = accountSearchProblem(search)
      if (problem) throw new UserFacingError(problem)
      const wanted = search.trim().replace(/\s+/g, ' ')
      if (!apiMode) {
        const folded = wanted.toLowerCase()
        return SAMPLE_ACCOUNTS.filter((a) => a.name.toLowerCase().includes(folded) || a.email.startsWith(folded))
      }
      const res = await call(`/accounts?${query({ search: wanted })}`)
      if (res.status === 429) throw new UserFacingError('You have searched many times in the last hour. Try again later.')
      if (!isOk(res)) throw failure(res, 'The search could not be made.')
      return items(res.body).map(toFoundAccount)
    },

    async createGrant(input: GrantInput, idempotencyKey: string = newIdempotencyKey()): Promise<RoleGrant> {
      allow('access.grant')
      const problem = grantProblem(input, new Date(now()))
      if (problem) throw new UserFacingError(problem)
      const until = input.validUntilDate.trim() ? endOfOrgDay(input.validUntilDate.trim()) : null
      if (!apiMode) {
        mockStepUp()
        if (input.userId.trim().toLowerCase() === signedInUser.accountId.toLowerCase()) throw new UserFacingError('You cannot grant a role to yourself.')
        const holder = SAMPLE_ACCOUNTS.find((a) => a.id === input.userId.trim().toLowerCase())
        const created: RoleGrant = {
          ...mockAccess(input.scope, input.sensitivityTier),
          id: mockId(),
          userId: input.userId.trim().toLowerCase(),
          userName: holder?.name ?? '',
          userEmail: holder?.email ?? null,
          role: input.role,
          hasSafeguardingGrant: input.hasSafeguardingGrant,
          validFrom: iso(),
          validUntil: until,
          approvedById: signedInUser.accountId || null,
          revokedAt: null,
          createdAt: iso(),
        }
        mockGrants = [...mockGrants, created]
        return { ...created }
      }
      const body = {
        user_id: input.userId.trim(),
        role: input.role,
        ...scopeBody(input.scope),
        sensitivity_tier: input.sensitivityTier,
        has_safeguarding_grant: input.hasSafeguardingGrant,
        valid_until: until,
        reason: input.reason.trim(),
      }
      const res = await call('/grants', json('POST', body, idempotencyKey))
      if (res.status === 404) throw new UserFacingError('No account has that id, or its scope is no longer registered.')
      if (res.status === 409) throw new UserFacingError('That person already holds this role in this scope.')
      if (!isOk(res)) throw failure(res, 'The role could not be granted.')
      return toGrant(res.body)
    },

    /** The holder's sessions end at their next request. */
    async revokeGrant(id: string, reason: string, idempotencyKey: string = newIdempotencyKey()): Promise<RoleGrant> {
      allow('access.revoke')
      const target = id.trim()
      const problem = target ? reasonProblem(reason) : 'Choose a grant.'
      if (problem) throw new UserFacingError(problem)
      if (!apiMode) {
        mockStepUp()
        const found = mockGrants.find((g) => g.id === target)
        if (!found) throw new UserFacingError('That grant no longer exists.')
        if (found.revokedAt) throw new UserFacingError(ALREADY_CHANGED)
        const revoked = { ...found, revokedAt: iso() }
        mockGrants = mockGrants.map((g) => (g.id === target ? revoked : g))
        return { ...revoked }
      }
      const res = await call(`/grants/${encodeURIComponent(target)}/revoke`, json('POST', { reason: reason.trim() }, idempotencyKey))
      if (res.status === 404 || res.status === 409) throw new UserFacingError(ALREADY_CHANGED)
      if (!isOk(res)) throw failure(res, 'The grant could not be revoked.')
      return toGrant(res.body)
    },

    async listInvitations(offset = 0): Promise<Page<Invitation>> {
      allow('access.roster')
      if (!apiMode) return page(mockInvitations.slice().reverse(), offset)
      const res = await call(`/invitations?${query({ offset, limit: PAGE_SIZE })}`)
      if (!isOk(res)) throw failure(res, 'Invitations could not be loaded.')
      const rows = items(res.body).map(toInvitation)
      return { rows, hasMore: rows.length === PAGE_SIZE }
    },

    /** The link is emailed to the person; the server never returns it. */
    async createInvitation(input: InvitationInput, idempotencyKey: string = newIdempotencyKey()): Promise<Invitation> {
      allow('access.invite')
      const problem = invitationProblem(input)
      if (problem) throw new UserFacingError(problem)
      const email = input.email.trim()
      if (!apiMode) {
        mockStepUp()
        const created: Invitation = {
          ...mockAccess(input.scope, input.sensitivityTier),
          id: mockId(),
          email: email.toLowerCase(),
          intendedRole: input.role,
          invitedById: signedInUser.accountId || null,
          createdAt: iso(),
          expiresAt: new Date(now() + input.expiresInHours * 3_600_000).toISOString(),
          consumedAt: null,
          revokedAt: null,
          emailState: null,
        }
        mockInvitations = [...mockInvitations, created]
        return { ...created }
      }
      const body = { email, intended_role: input.role, ...scopeBody(input.scope), sensitivity_tier: input.sensitivityTier, expires_in_hours: input.expiresInHours, reason: input.reason.trim() }
      const res = await call('/invitations', json('POST', body, idempotencyKey))
      if (res.status === 409) throw new UserFacingError('That address already has an open invitation.')
      if (!isOk(res)) throw failure(res, 'The invitation could not be made.')
      return toInvitation(res.body)
    },

    async revokeInvitation(id: string, idempotencyKey: string = newIdempotencyKey()): Promise<Invitation> {
      allow('access.revoke')
      const target = id.trim()
      if (!target) throw new UserFacingError('Choose an invitation.')
      if (!apiMode) {
        mockStepUp()
        const found = mockInvitations.find((i) => i.id === target)
        if (!found) throw new UserFacingError('That invitation no longer exists.')
        if (found.revokedAt || found.consumedAt) throw new UserFacingError(ALREADY_CHANGED)
        const revoked = { ...found, revokedAt: iso() }
        mockInvitations = mockInvitations.map((i) => (i.id === target ? revoked : i))
        return { ...revoked }
      }
      const res = await call(`/invitations/${encodeURIComponent(target)}/revoke`, json('POST', {}, idempotencyKey))
      if (res.status === 404 || res.status === 409) throw new UserFacingError(ALREADY_CHANGED)
      if (!isOk(res)) throw failure(res, 'The invitation could not be revoked.')
      return toInvitation(res.body)
    },
  }
}

export type AccessAdminApi = ReturnType<typeof createAccessAdminApi>

export const accessAdminApi: AccessAdminApi = createAccessAdminApi({
  apiMode: isServerApiMode,
  baseUrl: apiBaseUrl,
  hasRecentStepUp: () => authApi.hasRecentStepUp(),
})

/** Query keys for the registry lists; every key starts with 'access-scopes' so one invalidation refreshes them all. */
export const scopeQueryKey = (kind: ScopeKind, parentId: string | null = null) => ['access-scopes', kind, parentId] as const

/** The most pages a picker reads; a longer list is cut off and says so rather than loading without end. */
export const MAX_PICKER_PAGES = 10

/** Every registered scope matching the filter, read page by page, for a picker. */
export async function listAllScopes(
  api: Pick<AccessAdminApi, 'listScopes'>,
  filter: { kind: ScopeKind; parentId?: string | null },
): Promise<{ scopes: RegisteredScope[]; truncated: boolean }> {
  const scopes: RegisteredScope[] = []
  for (let pageIndex = 0; pageIndex < MAX_PICKER_PAGES; pageIndex++) {
    const next = await api.listScopes({ ...filter, offset: pageIndex * PAGE_SIZE })
    scopes.push(...next.rows)
    if (!next.hasMore) return { scopes, truncated: false }
  }
  return { scopes, truncated: true }
}
