import { eventContext } from './authContext'
import { UserFacingError } from './errors'
import { beneficiaryStore, currentBeneficiaries } from './beneficiaryList'
import { counted } from './counted'
import { budgetLineStore, canSeeEventFinances, latestInEvent, retireAsync, sequence, settle } from './eventBudgets'
import { eventStore, isMission } from './eventStore'
import { createMockStore, type StoredRecord } from './mockStore'
import { currencies, type Currency } from './money'
import { loadedOnDemand } from './serverRecords'
import { assertAllowed, refusal, type Action, type Actor } from './permissions'
import { schoolNames } from './schoolDirectory'
import { signedInUser } from './session'

export const recipientKinds = ['BENEFICIARY', 'SCHOOL', 'NEED'] as const
export type RecipientKind = (typeof recipientKinds)[number]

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
  budgetLineId?: string | null
}

export interface AllocationApproval {
  by: string
  byId?: string
  at: string
}

export interface AllocationWithdrawal extends AllocationApproval {
  reason: string
}

export interface AllocationPayment extends AllocationApproval {
  reference: string
}

export interface MissionAllocation extends StoredRecord, AllocationTerms {
  eventId: string
  draftedBy: string[]
  draftedByIds?: string[]
  approval: AllocationApproval | null
  withdrawal: AllocationWithdrawal | null
  payment?: AllocationPayment | null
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

export const allocationCandidates = () => currentBeneficiaries().filter((b) => b.stage !== 'Graduate')

const shaped = (input: AllocationTerms): AllocationTerms => ({
  ...none,
  recipientKind: input.recipientKind,
  supportKind: input.supportKind,
  description: input.description.trim(),
  currency: input.currency,
  amountMinor: input.amountMinor,
  budgetLineId: input.budgetLineId ?? null,
  ...(input.recipientKind === 'BENEFICIARY' && { beneficiaryId: input.beneficiaryId }),
  ...(input.recipientKind === 'SCHOOL' && { schoolName: input.schoolName, count: input.count }),
  ...(input.recipientKind === 'NEED' && { need: input.need?.trim() ?? null, count: input.count }),
})

const termsChanged = (stored: AllocationTerms, next: AllocationTerms) =>
  (Object.keys(next) as (keyof AllocationTerms)[]).some((k) => (next[k] ?? null) !== (stored[k] ?? null))

const wholeCount = (count: number | null) => count !== null && Number.isSafeInteger(count) && count > 0

function recipientProblem(eventId: string, input: AllocationTerms, ownId?: string): string | null {
  switch (input.recipientKind) {
    case 'BENEFICIARY': {
      const student = allocationCandidates().find((b) => b.id === input.beneficiaryId)
      if (!student) return 'Find and choose a current student or schoolchild.'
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
  const line = clean.budgetLineId ? budgetLineStore.get(clean.budgetLineId) : null
  if (clean.budgetLineId && (!line || line.eventId !== eventId || line.archivedAt)) return 'Choose a budget line from this mission.'
  if (line && line.currency !== clean.currency) return `This budget line is in ${line.currency}. Enter the amount in ${line.currency}.`
  return recipientProblem(eventId, clean, ownId)
}

export type Approver = Actor & { name: string; memberId?: string }

const PAID = 'This allocation has been paid and can no longer change.'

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
  if (allocation.payment) return PAID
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
  draftedBy: [...new Set([...allocation.draftedBy, actor])],
  draftedByIds: [...new Set([...(allocation.draftedByIds ?? []), ...(actorId ? [actorId] : [])])],
})

const requireDraft = (allocation: MissionAllocation, doing: string) => {
  if (allocation.payment) throw new UserFacingError(PAID)
  if (allocation.approval) throw new UserFacingError(`Withdraw the approval before ${doing} this allocation.`)
}

export async function fetchMissionAllocations(eventId: string): Promise<MissionAllocation[]> {
  if (!canSeeEventFinances(eventId)) return []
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
    requireDraft(stored, 'changing')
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
    return allocationStore.updateAsync(stored.id, stored.version, {
      approval: { by: actor.name, byId: actor.memberId, at: new Date().toISOString() },
      withdrawal: null,
    })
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

const tookPart = ({ draftedByIds = [], draftedBy, approval }: MissionAllocation, actor: Approver) => {
  const ids = [...draftedByIds, approval?.byId]
  const names = [...draftedBy, approval?.by ?? '']
  return (actor.memberId !== undefined && ids.includes(actor.memberId)) || names.some((name) => normActor(name) === normActor(actor.name))
}

/** `takeMoney` runs once the payment is known to be allowed and the allocation is unchanged. */
export const payAllocation = (allocation: MissionAllocation, reference: string, takeMoney: (stored: MissionAllocation) => void) =>
  onMission(allocation.eventId, () => {
    const actor: Approver = signedInUser
    const stored = latest(allocation, allocation.eventId, allowedOn('allocation.disburse'))
    if (stored.archivedAt) throw new UserFacingError('Restore this allocation before paying it.')
    if (stored.payment) throw new UserFacingError(PAID)
    if (!stored.approval) throw new UserFacingError('This allocation needs an approval before it is paid.')
    if (tookPart(stored, actor)) throw new UserFacingError('You drafted or approved this allocation, so someone else must pay it.')
    checked(allocationProblem(stored.eventId, stored, stored.id))
    takeMoney(stored)
    return allocationStore.updateAsync(stored.id, stored.version, {
      payment: { by: actor.name, byId: actor.memberId, at: new Date().toISOString(), reference: reference.trim() },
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
      requireDraft(stored, 'archiving')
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

export const allocationFootprint = (eventId: string) =>
  counted(allocationsOf(eventId).length, 'mission allocation', 'mission allocations')[0] ?? null

export async function removeAllocationsOfDeletedEvent(eventId: string) {
  assertAllowed(signedInUser, 'event.delete', eventContext(eventId))
  const parent = eventStore.get(eventId)
  if (!parent || !parent.archivedAt) throw new Error(`${eventId} is not archived, so its allocations are kept`)
  await allocationStore.refresh()
  await retireAsync(allocationStore, allocationsOf(eventId))
}
