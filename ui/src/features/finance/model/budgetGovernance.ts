import { formatDate } from '@/lib/dates'
import { formatMoney, type Currency } from '@/lib/money'
import { wordsOf, type Badge, type BudgetCategory } from './enums'
import { NO_NAMES } from './ledgerViews'

export const HIERARCHY_LEVELS = ['ORGANIZATION_MASTER', 'COMMITTEE', 'PROGRAMME_CYCLE', 'EVENT', 'SCHOOL'] as const
export type HierarchyLevel = (typeof HIERARCHY_LEVELS)[number]
export type BudgetStatus = 'DRAFT' | 'PENDING_RATIFICATION' | 'ACTIVE' | 'FROZEN' | 'CLOSED'
export const ENCUMBRANCE_SOURCES = ['PURCHASE_COMMITMENT', 'MISSION_ALLOCATION', 'SCHOLARSHIP_AWARD', 'IMPREST_ADVANCE', 'SAFEGUARDING_CASE'] as const
export type EncumbranceSource = (typeof ENCUMBRANCE_SOURCES)[number]
export type VirementTier = 'INTRA_MINOR' | 'INTRA_MAJOR' | 'CROSS_COMMITTEE'
export type VirementStatus = 'PROPOSED' | 'SOURCE_APPROVED' | 'EXECUTED'
export type OverrideStatus = 'REQUESTED' | 'APPROVED'
export type RestrictionKind = 'UNRESTRICTED' | 'BOARD_DESIGNATED' | 'DONOR_RESTRICTED_PURPOSE' | 'DONOR_RESTRICTED_TIME'

/** Shares are in hundredths of a percent, as the server counts them. */
export const BPS = 10_000
export const MAX_VARIANCE_BPS = 1_500
export const MAX_MINOR_VIREMENT_BPS = 1_000
export const MAX_BUDGET_LINES = 200
export const MAX_BUDGET_TITLE = 200
const MAX_MINOR = Number.MAX_SAFE_INTEGER

export const NAMES_A_SUBJECT: ReadonlySet<HierarchyLevel> = new Set(['PROGRAMME_CYCLE', 'EVENT', 'SCHOOL'])

export interface PoolRestriction {
  kind: RestrictionKind
  allowed_committee_ids: string[]
  allowed_categories: BudgetCategory[]
  max_admin_overhead_bps: number | null
  available_from: string | null
  expires_on: string | null
}

export const NO_RESTRICTION: PoolRestriction = {
  kind: 'UNRESTRICTED',
  allowed_committee_ids: [],
  allowed_categories: [],
  max_admin_overhead_bps: null,
  available_from: null,
  expires_on: null,
}

export interface LineFigures {
  readonly original_approved_minor: number
  readonly approved_minor: number
  readonly variance_override_minor: number
  readonly encumbered_minor: number
  readonly disbursed_minor: number
  readonly cumulative_virement_out_minor: number
}

/** Exact however large the amounts, which plain numbers are not once multiplied. */
const withinBps = (part: number, whole: number, bps: number) => BigInt(part) * BigInt(BPS) <= BigInt(whole) * BigInt(bps)

export const ceilingOf = (line: Pick<LineFigures, 'approved_minor' | 'variance_override_minor'>) => line.approved_minor + line.variance_override_minor
const committedOf = (line: Pick<LineFigures, 'encumbered_minor' | 'disbursed_minor'>) => line.encumbered_minor + line.disbursed_minor
export const headroomOf = (line: Omit<LineFigures, 'original_approved_minor' | 'cumulative_virement_out_minor'>) => ceilingOf(line) - committedOf(line)
/** An override lets a line overspend. It is not money to give to another. */
export const movableOf = (line: LineFigures) => Math.max(0, line.approved_minor - committedOf(line))

export const overrideLeft = (line: LineFigures) =>
  Math.max(0, Number((BigInt(line.approved_minor) * BigInt(MAX_VARIANCE_BPS)) / BigInt(BPS)) - line.variance_override_minor)

export interface Move {
  readonly source: LineFigures
  readonly target: LineFigures
  readonly amount: number
  readonly isSameCommittee: boolean
  readonly smallMax: number
}

/** Earlier moves out of the line count, so a large one cannot be split into small ones. */
export function tierOf({ source, amount, isSameCommittee, smallMax }: Omit<Move, 'target'>): VirementTier {
  if (!isSameCommittee) return 'CROSS_COMMITTEE'
  const moved = source.cumulative_virement_out_minor + amount
  return amount <= smallMax && withinBps(moved, source.original_approved_minor, MAX_MINOR_VIREMENT_BPS) ? 'INTRA_MINOR' : 'INTRA_MAJOR'
}

export function moveProblem({ source, target, amount }: Move): string | null {
  if (!Number.isSafeInteger(amount) || amount <= 0) return 'Enter an amount above zero, with at most two decimals.'
  if (amount > movableOf(source)) return 'The line this comes from does not have that much left uncommitted.'
  if (!withinBps(source.variance_override_minor, source.approved_minor - amount, MAX_VARIANCE_BPS)) return 'What is allowed above this line’s ceiling would pass 15% of what is left approved for it.'
  return target.approved_minor + amount > MAX_MINOR ? 'This amount would take the line above the largest ceiling that can be recorded.' : null
}

export interface CeilingChange {
  readonly before: number
  readonly after: number
}

/** What each ceiling becomes, for saying so before the money moves. */
export const ceilingsAfter = ({ source, target, amount }: Move): { source: CeilingChange; target: CeilingChange } => ({
  source: { before: ceilingOf(source), after: ceilingOf(source) - amount },
  target: { before: ceilingOf(target), after: ceilingOf(target) + amount },
})

export const tierNeeds: Record<VirementTier, string> = {
  INTRA_MINOR: 'The chair can agree to this without a motion.',
  INTRA_MAJOR: 'This is too large to agree without a vote, so the chair needs a finance motion the committee adopted.',
  CROSS_COMMITTEE: 'This committee needs an adopted finance motion, and then the chair of the other committee has to accept it.',
}

interface MoveSides {
  readonly status: VirementStatus
  readonly source: { readonly workspace_id: string }
  readonly target: { readonly workspace_id: string }
}

/** Whether a move waits for this committee to agree. */
export const isWaitingFor = ({ status, source, target }: MoveSides, workspaceId: string) =>
  (status === 'PROPOSED' && source.workspace_id === workspaceId) || (status === 'SOURCE_APPROVED' && target.workspace_id === workspaceId)

export interface WaterfallPart {
  readonly key: 'disbursed' | 'encumbered' | 'headroom'
  readonly label: string
  readonly minor: number
  readonly percent: number
}

/** The ceiling from what is paid to what is left. The parts always add up to the whole bar. */
export function waterfallOf(line: Omit<LineFigures, 'original_approved_minor' | 'cumulative_virement_out_minor'>): WaterfallPart[] {
  const ceiling = ceilingOf(line)
  const share = (minor: number) => (ceiling > 0 ? (minor / ceiling) * 100 : 0)
  const left = headroomOf(line)
  return [
    { key: 'disbursed', label: 'Paid', minor: line.disbursed_minor, percent: share(line.disbursed_minor) },
    { key: 'encumbered', label: 'Reserved', minor: line.encumbered_minor, percent: share(line.encumbered_minor) },
    { key: 'headroom', label: 'Left', minor: left, percent: share(left) },
  ]
}

export const waterfallText = (parts: readonly WaterfallPart[], currency: Currency) => parts.map(({ label, minor }) => `${label} ${formatMoney(minor, currency)}`).join(', ')

export interface SeatPowers {
  /** Drafts the budget, reserves money, and asks for more or for a move. */
  readonly keeps: boolean
  readonly approves: boolean
  readonly chairs: boolean
}

export const powersOf = (office: string | null): SeatPowers => ({
  keeps: office === 'treasurer',
  approves: office === 'chair' || office === 'approver',
  chairs: office === 'chair',
})

const neutral = 'bg-surface-muted text-ink-soft'
const waiting = 'bg-warning/10 text-warning'
const good = 'bg-success/10 text-success'

export const budgetBadges: Record<BudgetStatus, Badge> = {
  DRAFT: { label: 'Draft', tone: neutral },
  PENDING_RATIFICATION: { label: 'Waiting for a motion', tone: waiting },
  ACTIVE: { label: 'Active', tone: good },
  FROZEN: { label: 'Frozen', tone: waiting },
  CLOSED: { label: 'Closed', tone: neutral },
}

export const virementBadges: Record<VirementStatus, Badge> = {
  PROPOSED: { label: 'Waiting for the chair', tone: waiting },
  SOURCE_APPROVED: { label: 'Waiting for the other committee', tone: waiting },
  EXECUTED: { label: 'Moved', tone: good },
}

export const overrideBadges: Record<OverrideStatus, Badge> = {
  REQUESTED: { label: 'Waiting for approval', tone: waiting },
  APPROVED: { label: 'Allowed', tone: good },
}

export const levelLabel: Record<HierarchyLevel, string> = {
  ORGANIZATION_MASTER: 'Whole organization',
  COMMITTEE: 'Committee',
  PROGRAMME_CYCLE: 'Programme cycle',
  EVENT: 'Event',
  SCHOOL: 'School',
}

export const sourceLabel: Record<EncumbranceSource, string> = {
  PURCHASE_COMMITMENT: 'Purchase order',
  MISSION_ALLOCATION: 'Event allocation',
  SCHOLARSHIP_AWARD: 'Scholarship award',
  IMPREST_ADVANCE: 'Cash advance',
  SAFEGUARDING_CASE: 'Safeguarding case',
}

/**
 * What a committee can reserve money for here. A payment finds what was reserved for an allocation by that allocation,
 * which cannot be chosen here. A case is only ever named inside a safeguarding committee.
 */
export const sourcesFor = (isSafeguarding: boolean) =>
  ENCUMBRANCE_SOURCES.filter((source) => source !== 'MISSION_ALLOCATION' && (isSafeguarding || source !== 'SAFEGUARDING_CASE'))

/** Under every field for free words, because what a budget says is kept. */
export const noNames = (isSafeguarding: boolean) => (isSafeguarding ? 'Never name the child or the case. This is kept for good.' : NO_NAMES)

export const RESTRICTION_KINDS = ['UNRESTRICTED', 'BOARD_DESIGNATED', 'DONOR_RESTRICTED_PURPOSE', 'DONOR_RESTRICTED_TIME'] as const satisfies readonly RestrictionKind[]

export const restrictionLabel: Record<RestrictionKind, string> = {
  UNRESTRICTED: 'No conditions',
  BOARD_DESIGNATED: 'Set aside by the board',
  DONOR_RESTRICTED_PURPOSE: 'Restricted by the donor to a purpose',
  DONOR_RESTRICTED_TIME: 'Restricted by the donor to a time',
}

/** The conditions on a pool's money, in words. */
export function restrictionText(restriction: PoolRestriction): string {
  const { allowed_committee_ids: committees, allowed_categories: categories, max_admin_overhead_bps: overhead, available_from: from, expires_on: until } = restriction
  const limits = [
    committees.length > 0 && `for ${committees.length === 1 ? 'one committee' : `${committees.length} committees`} only`,
    categories.length > 0 && `for ${categories.map((one) => wordsOf(one).toLowerCase()).join(', ')} only`,
    overhead !== null && `at most ${overhead / 100}% for running costs`,
    from !== null && `from ${formatDate(from)}`,
    until !== null && `until ${formatDate(until)}`,
  ].filter(Boolean)
  return [restrictionLabel[restriction.kind], ...limits].join(', ')
}

export function restrictionProblem(restriction: PoolRestriction): string | null {
  const { kind, max_admin_overhead_bps: overhead, available_from: from, expires_on: until } = restriction
  if (kind === 'DONOR_RESTRICTED_PURPOSE' && restriction.allowed_committee_ids.length === 0 && restriction.allowed_categories.length === 0) return 'Name the committees or categories this money is restricted to.'
  if (kind === 'DONOR_RESTRICTED_TIME' && from === null && until === null) return 'Give the dates this money is restricted to.'
  if (overhead !== null && !(Number.isInteger(overhead) && overhead >= 0 && overhead <= BPS)) return 'The limit for running costs is between 0% and 100%, with at most two decimals.'
  return from && until && until < from ? 'The restriction ends before it starts.' : null
}
