import { beneficiaryStatuses, type BeneficiaryStatus } from './beneficiaryStatus'
import { beneficiaryContext, isBeneficiaryArchived } from './beneficiaryProfileStore'
import { partsOfIso } from './dates'
import { UserFacingError } from './errors'
import { registerMockReset } from './mockStore'
import { assertAllowed, canAccessSection } from './permissions'
import { signedInUser } from './session'

export interface StatusChange {
  id: string
  date: string
  from: BeneficiaryStatus | null
  to: BeneficiaryStatus
  staff: string
  note?: string
}

interface StatusSeed {
  date: string
  status: BeneficiaryStatus
  staff: string
  note?: string
}

const STORAGE_KEY = 'benems.statusHistory.v1'

const history: Readonly<Record<string, readonly StatusSeed[]>> = {
  'BEN-2025-000123': [{ date: '2025-01-13', status: 'Active', staff: 'Grace Wanjiku' }],
  'BEN-2025-000124': [{ date: '2025-01-14', status: 'Active', staff: 'Daniel Otieno' }],
  'BEN-2025-000131': [
    { date: '2025-01-20', status: 'Active', staff: 'Grace Wanjiku' },
    { date: '2025-03-02', status: 'Needs Follow-up', staff: 'Grace Wanjiku', note: 'Absent from school for two weeks.' },
  ],
  'BEN-2024-000087': [{ date: '2024-01-15', status: 'Active', staff: 'Esther Mwangi' }],
  'BEN-2024-000092': [
    { date: '2024-01-16', status: 'Active', staff: 'Daniel Otieno' },
    { date: '2025-01-28', status: 'On Hold', staff: 'Daniel Otieno', note: 'Support paused pending a fees agreement with the school.' },
  ],
  'BEN-2023-000045': [
    { date: '2023-01-16', status: 'Active', staff: 'Esther Mwangi' },
    { date: '2024-12-10', status: 'Graduated Secondary', staff: 'Esther Mwangi', note: 'Sat KCSE and completed secondary school.' },
  ],
  'BEN-2025-000140': [
    { date: '2025-03-17', status: 'Awaiting Placement', staff: 'Samuel Kiptoo', note: 'Enrolled while waiting for a Form 1 place.' },
  ],
  'BEN-2024-000101': [
    { date: '2024-01-22', status: 'Active', staff: 'Grace Wanjiku' },
    { date: '2025-02-14', status: 'Needs Follow-up', staff: 'Grace Wanjiku', note: 'Father out of work; fees top-up requested.' },
    { date: '2025-04-11', status: 'Active', staff: 'Grace Wanjiku', note: 'Household income restored; support continues as normal.' },
  ],
  'BEN-2023-000052': [
    { date: '2023-01-23', status: 'Active', staff: 'Samuel Kiptoo' },
    { date: '2025-02-20', status: 'Transferred', staff: 'Samuel Kiptoo', note: 'Moved to a school nearer home.' },
  ],
  'BEN-2024-000110': [{ date: '2024-01-29', status: 'Active', staff: 'Samuel Kiptoo' }],
  'BEN-2022-000018': [
    { date: '2022-01-17', status: 'Active', staff: 'Esther Mwangi' },
    { date: '2024-08-14', status: 'Inactive', staff: 'Esther Mwangi', note: 'Family moved away with no forwarding contact.' },
  ],
  'BEN-2025-000152': [
    { date: '2025-01-15', status: 'Active', staff: 'Daniel Otieno' },
    { date: '2025-04-01', status: 'Needs Follow-up', staff: 'Daniel Otieno', note: 'Guardian unreachable twice.' },
  ],
  'BEN-2024-000115': [{ date: '2024-01-24', status: 'Active', staff: 'Grace Wanjiku' }],
  'BEN-2025-000158': [{ date: '2025-02-03', status: 'Active', staff: 'Samuel Kiptoo' }],
}

type StoredStatusMap = Record<string, StatusChange[]>

function hasOwn<T extends object>(obj: T, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(obj, key)
}

function readStored(): StoredStatusMap {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return {}
    const parsed: unknown = JSON.parse(raw)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as StoredStatusMap) : {}
  } catch {
    return {}
  }
}

function writeStored(map: StoredStatusMap) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(map))
  } catch {
    // Ignore storage quota / private mode errors.
  }
}

function clearStatusHistory() {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // Ignore storage access errors.
  }
}

/** Wipes the whole store: a settings reset, limited to system admins and technical operators. */
export function resetStatusHistory() {
  assertAllowed(signedInUser, 'settings.reset', { grantExpiresAt: signedInUser.grantExpiresAt })
  clearStatusHistory()
}

/** Permanently removes one beneficiary's data, as part of deleting the archived beneficiary. */
export function purgeStatusHistory(beneficiaryId: string) {
  assertAllowed(signedInUser, 'beneficiary.delete', beneficiaryContext(beneficiaryId))
  const id = beneficiaryId.trim()
  if (!id) return
  const all = readStored()
  if (!hasOwn(all, id)) return
  delete all[id]
  writeStored(all)
}

registerMockReset('statusHistory', clearStatusHistory)

let statusSeq = 0

export function recordStatusChange(
  beneficiaryId: string,
  change: Omit<StatusChange, 'id'>,
): StatusChange {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const id = beneficiaryId.trim()
  if (!id) throw new UserFacingError('A beneficiary identifier is required.')
  if (isBeneficiaryArchived(id)) {
    throw new UserFacingError('This beneficiary is archived. Restore them before recording changes.')
  }
  if (!(beneficiaryStatuses as readonly string[]).includes(change.to)) {
    throw new UserFacingError('Choose a valid beneficiary status.')
  }
  if (change.from !== null && change.from === change.to) {
    throw new UserFacingError('Choose a different status to record a change.')
  }
  if (!partsOfIso(change.date)) {
    throw new UserFacingError('Enter a valid effective date (YYYY-MM-DD).')
  }
  statusSeq += 1
  const entry: StatusChange = {
    ...change,
    id: `${id}-status-${Date.now()}-${statusSeq}`,
  }
  const all = readStored()
  const prev = hasOwn(all, id) && Array.isArray(all[id]) ? all[id] : []
  all[id] = [entry, ...prev]
  writeStored(all)
  return entry
}

export async function fetchStatusHistory(beneficiaryId: string): Promise<StatusChange[]> {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) return []
  const id = beneficiaryId.trim()
  const seeds = hasOwn(history, id) ? history[id] : []
  const seeded: StatusChange[] = seeds
    .map((seed, i) => ({
      id: `${id}-status-${i}`,
      date: seed.date,
      from: i === 0 ? null : seeds[i - 1].status,
      to: seed.status,
      staff: seed.staff,
      note: seed.note,
    }))
    .reverse()
  const all = readStored()
  const recorded = hasOwn(all, id) && Array.isArray(all[id]) ? all[id] : []
  return [...recorded, ...seeded].sort((a, b) => b.date.localeCompare(a.date))
}
