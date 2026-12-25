import { eventContext, eventIsReadable } from './authContext'
import { UserFacingError } from './errors'
import { beneficiaryStore, collegeBeneficiaries } from './beneficiaryList'
import { counted } from './counted'
import { formatDate } from './dates'
import { currencies, latestInEvent, retireAsync, sequence, settle, type Currency } from './eventBudgets'
import { eventStore, isMission } from './eventStore'
import { createMockStore, type StoredRecord } from './mockStore'
import { loadedOnDemand } from './serverRecords'
import { assertAllowed, refusal, type Action, type Actor } from './permissions'
import { schoolNames } from './schoolDirectory'
import { signedInUser } from './session'

export const recipientKinds = ['BENEFICIARY', 'SCHOOL', 'NEED'] as const
export type RecipientKind = (typeof recipientKinds)[number]

export const recipientKindLabel: Record<RecipientKind, string> = {
  BENEFICIARY: 'College student',
  SCHOOL: 'School, as a count of students',
  NEED: 'Need, as a count of people',
}

export const supportKinds = ['SCHOLARSHIP', 'SUPPORT'] as const
export type SupportKind = (typeof supportKinds)[number]

export interface AllocationTerms {
  recipientKind: RecipientKind
  beneficiaryId: string | null
  schoolName: string | null
  need: string | null
  count: number | null
  supportKind: SupportKind
  description: string
  currency: Currency
  amountMinor: number
}

export interface AllocationApproval {
  by: string
  at: string
}

export interface AllocationWithdrawal extends AllocationApproval {
  reason: string
}

export interface MissionAllocation extends StoredRecord, AllocationTerms {
  eventId: string
  draftedBy: string[]
  draftedByIds?: string[]
  approval: AllocationApproval | null
  withdrawal: AllocationWithdrawal | null
}

export type AllocationInput = AllocationTerms

const fresh = { version: 1, archivedAt: null } as const
const none = { beneficiaryId: null, schoolName: null, need: null, count: null } as const
const approved = (drafter: string, by: string, at: string) => ({ draftedBy: [drafter], approval: { by, at }, withdrawal: null })
const drafted = (drafter: string) => ({ draftedBy: [drafter], approval: null, withdrawal: null })

export const allocationStore = createMockStore<MissionAllocation>({
  key: 'missionAllocations',
  serverStore: loadedOnDemand<MissionAllocation>(),
  revision: 3,
  nextId: sequence('AL'),
  seed: [
    { ...fresh, ...none, ...approved('Daniel Otieno', 'Esther Mwangi', '2026-11-03T10:00:00Z'), id: 'AL-001', eventId: 'MT-2027', recipientKind: 'BENEFICIARY', beneficiaryId: 'BEN-2022-000201', supportKind: 'SCHOLARSHIP', description: 'Second-year fees top-up', currency: 'KES', amountMinor: 4500000 },
    { ...fresh, ...none, ...approved('Samuel Kiptoo', 'Grace Wanjiku', '2026-11-04T09:30:00Z'), id: 'AL-002', eventId: 'MT-2027', recipientKind: 'SCHOOL', schoolName: 'Bishop Lawi Imathiu Secondary School', count: 40, supportKind: 'SUPPORT', description: 'Revision books for Form 4 candidates', currency: 'KES', amountMinor: 6000000 },
    { ...fresh, ...none, ...drafted('Daniel Otieno'), id: 'AL-003', eventId: 'MT-2027', recipientKind: 'NEED', need: 'Sanitary supplies', count: 120, supportKind: 'SUPPORT', description: 'One term of supplies', currency: 'USD', amountMinor: 50000 },
    { ...fresh, ...none, ...drafted('Grace Wanjiku'), id: 'AL-004', eventId: 'MT-2027', recipientKind: 'SCHOOL', schoolName: 'Kaaga Girls', count: 35, supportKind: 'SUPPORT', description: 'Laboratory reagents for Form 3', currency: 'KES', amountMinor: 2500000 },
  ],
})

const active = (rows: readonly MissionAllocation[]) => rows.filter((r) => !r.archivedAt)

export const allocationsOf = (eventId: string) => allocationStore.list().filter((a) => a.eventId === eventId)

export const allocationCandidates = () => collegeBeneficiaries()

const shaped = (input: AllocationTerms): AllocationTerms => ({
  ...none,
  recipientKind: input.recipientKind,
  supportKind: input.supportKind,
  description: input.description.trim(),
  currency: input.currency,
  amountMinor: input.amountMinor,
  ...(input.recipientKind === 'BENEFICIARY' && { beneficiaryId: input.beneficiaryId }),
  ...(input.recipientKind === 'SCHOOL' && { schoolName: input.schoolName, count: input.count }),
  ...(input.recipientKind === 'NEED' && { need: input.need?.trim() ?? null, count: input.count }),
})

const termsChanged = (stored: AllocationTerms, next: AllocationTerms) =>
  (Object.keys(next) as (keyof AllocationTerms)[]).some((k) => next[k] !== stored[k])

const wholeCount = (count: number | null) => count !== null && Number.isSafeInteger(count) && count > 0

function recipientProblem(eventId: string, input: AllocationTerms, ownId?: string): string | null {
  switch (input.recipientKind) {
    case 'BENEFICIARY': {
      const student = collegeBeneficiaries().find((b) => b.id === input.beneficiaryId)
      if (!student) return 'Choose a current college student. Mission allocations never name school children.'
      const taken = active(allocationsOf(eventId)).some(
        (a) => a.id !== ownId && a.beneficiaryId === student.id && a.supportKind === input.supportKind,
      )
      return taken ? `${student.name} already has this kind of allocation on this mission. Edit that one instead.` : null
    }
    case 'SCHOOL':
      if (!input.schoolName || !schoolNames.includes(input.schoolName)) return 'Choose a school from the school directory.'
      return wholeCount(input.count) ? null : 'Enter how many students this supports, as a whole number above zero.'
    case 'NEED':
      if (!input.need) return 'Name the need this supports.'
      if (input.need.length > 80) return 'Keep the need to 80 characters or fewer.'
      return wholeCount(input.count) ? null : 'Enter how many people this supports, as a whole number above zero.'
  }
}

export function allocationProblem(eventId: string, input: AllocationTerms, ownId?: string): string | null {
  const clean = shaped(input)
  if (!clean.description) return 'Describe what this allocation pays for.'
  if (!currencies.includes(clean.currency)) return 'Choose a currency.'
  if (!Number.isSafeInteger(clean.amountMinor) || clean.amountMinor <= 0) return 'Enter an amount above zero, with at most two decimals.'
  return recipientProblem(eventId, clean, ownId)
}

export type Approver = Actor & { name: string; memberId?: string }

const normActor = (name: string) => name.trim().toLowerCase()

const isDrafter = (allocation: MissionAllocation, actor: Approver) => {
  if (actor.memberId && allocation.draftedByIds?.includes(actor.memberId)) return true
  const actorKey = normActor(actor.name)
  return Boolean(actorKey) && allocation.draftedBy.some((n) => normActor(n) === actorKey)
}

/** Approval context: the mission's EVENT scope, and separation of duties against everyone who drafted it. */
export const approvalContext = (allocation: MissionAllocation) =>
  eventContext(allocation.eventId, { disallowActorIds: allocation.draftedByIds ?? [] })

export function approvalProblem(allocation: MissionAllocation, actor: Approver): string | null {
  if (allocation.archivedAt) return 'Restore this allocation before approving it.'
  if (allocation.approval) return 'This allocation is already approved.'
  if (isDrafter(allocation, actor)) return 'You drafted or changed this allocation, so someone else must approve it.'
  return refusal(actor, 'allocation.approve', approvalContext(allocation))
}

const withdrawalRefusal = (allocation: MissionAllocation, actor: Approver): string | null => {
  if (allocation.archivedAt) return 'Restore this allocation before withdrawing its approval.'
  if (!allocation.approval) return 'This allocation is not approved, so there is no approval to withdraw.'
  return refusal(actor, 'allocation.withdrawApproval', eventContext(allocation.eventId))
}

export const maxWithdrawalReason = 300

const reasonProblem = (reason: string) => {
  const given = reason.trim()
  if (!given) return 'Give a reason for withdrawing the approval.'
  return given.length > maxWithdrawalReason ? `Keep the reason to ${maxWithdrawalReason} characters or fewer.` : null
}

const redrafted = (allocation: MissionAllocation, actor: string, actorId?: string) => ({
  approval: null,
  draftedBy: allocation.approval ? [actor] : [...new Set([...allocation.draftedBy, actor])],
  draftedByIds: allocation.approval
    ? actorId ? [actorId] : []
    : [...new Set([...(allocation.draftedByIds ?? []), ...(actorId ? [actorId] : [])])],
})

export async function fetchMissionAllocations(eventId: string): Promise<MissionAllocation[]> {
  if (!eventIsReadable(eventId)) return []
  await Promise.all([allocationStore.refresh(), beneficiaryStore.refresh()])
  return allocationsOf(eventId)
}

const onMission = <T>(eventId: string, work: () => T | Promise<T>, allowCancelled = false) =>
  settle(
    eventId,
    async () => {
      const event = eventStore.get(eventId)
      if (!event || !isMission(event)) throw new UserFacingError('Allocations belong to mission trips.')
      if (!allowCancelled && event.phase === 'CANCELLED') {
        throw new UserFacingError('This mission is cancelled, so its allocations cannot be changed.')
      }
      await Promise.all([allocationStore.refresh(), beneficiaryStore.refresh()])
      return await work()
    },
    {
      archived: 'This mission is archived. Restore it before changing its allocations.',
      deleted: 'This mission has been deleted, so its allocations can no longer be changed.',
    },
    true,
  )

const checked = (problem: string | null) => {
  if (problem) throw new UserFacingError(problem)
}

const latest = (allocation: MissionAllocation, expectedEventId: string, authorize: (stored: MissionAllocation) => void) =>
  latestInEvent(allocationStore, allocation, expectedEventId, authorize, 'This allocation belongs to a different mission.')

const allowedOn = (action: Action) => (stored: MissionAllocation) =>
  assertAllowed(signedInUser, action, eventContext(stored.eventId))

/** Writes always act as the signed-in user: drafter names and ids come from the session, never from the caller. */
const sessionActor = () => ({ actor: signedInUser.name, actorId: signedInUser.memberId })

export const saveAllocation = (eventId: string, input: AllocationInput, base?: MissionAllocation) =>
  onMission(eventId, () => {
    assertAllowed(signedInUser, 'allocation.edit', eventContext(eventId))
    const { actor, actorId } = sessionActor()
    checked(allocationProblem(eventId, input, base?.id))
    const terms = shaped(input)
    if (!base) {
      return allocationStore.createAsync({
        ...terms,
        eventId,
        draftedBy: [actor],
        draftedByIds: actorId ? [actorId] : [],
        approval: null,
        withdrawal: null,
      })
    }
    const stored = latest(base, eventId, allowedOn('allocation.edit'))
    if (stored.archivedAt) throw new UserFacingError('Restore this allocation before editing it.')
    return allocationStore.updateAsync(
      stored.id,
      stored.version,
      termsChanged(stored, terms) ? { ...terms, ...redrafted(stored, actor, actorId) } : terms,
    )
  })

export const approveAllocation = (allocation: MissionAllocation) =>
  onMission(allocation.eventId, () => {
    const actor: Approver = signedInUser
    const stored = latest(allocation, allocation.eventId, (s) => {
      assertAllowed(actor, 'allocation.approve', eventContext(s.eventId))
      checked(approvalProblem(s, actor))
    })
    checked(allocationProblem(stored.eventId, stored, stored.id))
    return allocationStore.updateAsync(stored.id, stored.version, { approval: { by: actor.name, at: new Date().toISOString() }, withdrawal: null })
  })

export const withdrawApproval = (allocation: MissionAllocation, reason: string) =>
  onMission(allocation.eventId, () => {
    const actor: Approver = signedInUser
    const stored = latest(allocation, allocation.eventId, (s) => {
      assertAllowed(actor, 'allocation.withdrawApproval', eventContext(s.eventId))
      checked(withdrawalRefusal(s, actor))
    })
    checked(reasonProblem(reason))
    return allocationStore.updateAsync(stored.id, stored.version, {
      approval: null,
      withdrawal: { by: actor.name, at: new Date().toISOString(), reason: reason.trim() },
    })
  })

export const archiveAllocation = (allocation: MissionAllocation, reason: string) =>
  onMission(
    allocation.eventId,
    () => {
      assertAllowed(signedInUser, 'allocation.archive', eventContext(allocation.eventId))
      const cleanReason = reason.trim()
      if (!cleanReason) throw new UserFacingError('Give a reason for archiving this allocation.')
      const stored = latest(allocation, allocation.eventId, allowedOn('allocation.archive'))
      if (stored.archivedAt) throw new UserFacingError('This allocation is already archived.')
      return allocationStore.archiveAsync(stored.id, stored.version, cleanReason)
    },
    true,
  )

export const restoreAllocation = (allocation: MissionAllocation) =>
  onMission(allocation.eventId, async () => {
    assertAllowed(signedInUser, 'allocation.archive', eventContext(allocation.eventId))
    const { actor, actorId } = sessionActor()
    const stored = latest(allocation, allocation.eventId, allowedOn('allocation.archive'))
    if (!stored.archivedAt) throw new UserFacingError('This allocation is already active.')
    checked(allocationProblem(stored.eventId, stored, stored.id))
    const restored = await allocationStore.restoreAsync(stored.id, stored.version)
    try {
      return await allocationStore.updateAsync(restored.id, restored.version, redrafted(restored, actor, actorId))
    } catch (err) {
      await allocationStore.archiveAsync(restored.id, restored.version, stored.archiveReason ?? 'Restore rolled back').catch(() => {})
      throw err
    }
  })

export const deleteAllocation = (allocation: MissionAllocation) =>
  onMission(
    allocation.eventId,
    async () => {
      assertAllowed(signedInUser, 'allocation.delete', eventContext(allocation.eventId))
      const stored = latest(allocation, allocation.eventId, allowedOn('allocation.delete'))
      if (!stored.archivedAt) throw new UserFacingError('Archive this allocation before deleting it.')
      await allocationStore.removeAsync(stored.id, stored.version)
    },
    true,
  )

export function recipientLabel(allocation: MissionAllocation): { name: string; detail: string } {
  switch (allocation.recipientKind) {
    case 'BENEFICIARY': {
      const student = allocation.beneficiaryId ? beneficiaryStore.get(allocation.beneficiaryId) : undefined
      return { name: student?.name ?? 'Beneficiary no longer on record', detail: student ? `${student.id}, ${student.school}` : (allocation.beneficiaryId ?? '') }
    }
    case 'SCHOOL':
      return { name: allocation.schoolName ?? '', detail: counted(allocation.count ?? 0, 'student', 'students')[0] ?? '' }
    case 'NEED':
      return { name: allocation.need ?? '', detail: counted(allocation.count ?? 0, 'person', 'people')[0] ?? '' }
  }
}

const listed = (names: readonly string[]) =>
  names.length < 2 ? (names[0] ?? 'no one on record') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`

export interface ApprovalView {
  code: 'APPROVED' | 'DRAFT' | 'SENT_BACK'
  detail: string
  canApprove: boolean
  canWithdraw: boolean
}

const sentBackLine = ({ by, at, reason }: AllocationWithdrawal) => `Approval withdrawn by ${by}, ${formatDate(at)}: ${reason}. `

export function approvalView(allocation: MissionAllocation, viewer: Approver = signedInUser): ApprovalView {
  if (allocation.approval)
    return {
      code: 'APPROVED',
      detail: `Approved by ${allocation.approval.by}, ${formatDate(allocation.approval.at)}`,
      canApprove: false,
      canWithdraw: withdrawalRefusal(allocation, viewer) === null,
    }
  const code = allocation.withdrawal ? 'SENT_BACK' : 'DRAFT'
  const draftLine = `${allocation.withdrawal ? sentBackLine(allocation.withdrawal) : ''}Drafted by ${listed(allocation.draftedBy)}`
  if (isDrafter(allocation, viewer)) return { code, detail: `${draftLine}, so someone else approves it`, canApprove: false, canWithdraw: false }
  const roleProblem = refusal(viewer, 'allocation.approve', approvalContext(allocation))
  return {
    code,
    detail: roleProblem ? `${draftLine}. ${roleProblem}` : draftLine,
    canApprove: approvalProblem(allocation, viewer) === null,
    canWithdraw: false,
  }
}

export interface AllocationTotals {
  currency: Currency
  approved: number
  awaiting: number
  students: number
}

const sum = (rows: readonly MissionAllocation[], of: (a: MissionAllocation) => number) => rows.reduce((total, a) => total + of(a), 0)

const uniqueStudentsReached = (rows: readonly MissionAllocation[]) => {
  const uniqueBeneficiaries = new Set(
    rows.filter((a) => a.recipientKind === 'BENEFICIARY' && a.beneficiaryId).map((a) => a.beneficiaryId as string),
  ).size
  const schoolCounts = sum(rows, (a) => (a.recipientKind === 'SCHOOL' ? (a.count ?? 0) : 0))
  return uniqueBeneficiaries + schoolCounts
}

export const allocationTotals = (rows: readonly MissionAllocation[]): AllocationTotals[] =>
  currencies
    .map((currency) => {
      const inCurrency = active(rows).filter((r) => r.currency === currency)
      const approvedRows = inCurrency.filter((r) => r.approval)
      return {
        currency,
        approved: sum(approvedRows, (a) => a.amountMinor),
        awaiting: sum(inCurrency.filter((r) => !r.approval), (a) => a.amountMinor),
        students: uniqueStudentsReached(approvedRows),
      }
    })
    .filter((t) => t.approved > 0 || t.awaiting > 0)

export const allocationFootprint = (eventId: string) =>
  counted(allocationsOf(eventId).length, 'mission allocation', 'mission allocations')[0] ?? null

export async function removeAllocationsOfDeletedEvent(eventId: string) {
  assertAllowed(signedInUser, 'event.delete', eventContext(eventId))
  const parent = eventStore.get(eventId)
  if (!parent || !parent.archivedAt) throw new Error(`${eventId} is not archived, so its allocations are kept`)
  await allocationStore.refresh()
  await retireAsync(allocationStore, allocationsOf(eventId))
}

export const allocationKey = (eventId: string) => ['missionAllocations', eventId] as const
