import { beneficiaryStatuses, type BeneficiaryStatus } from './beneficiaryStatus'
import { assertLocalRecordWritable, beneficiaryContext, canReadBeneficiaryRecords } from './beneficiaryProfileStore'
import { orgTodayIso, partsOfIso } from './dates'
import { UserFacingError } from './errors'
import { registerMockReset } from './mockStore'
import { isApiMode, isServerApiMode } from './apiMode'
import {
  beneficiaryStore,
  updateBeneficiary,
  type BeneficiaryInput,
  type BeneficiarySummary,
  type BeneficiaryUpdateOptions,
} from './beneficiaryList'
import { changeStatus, fetchServerStatusHistory } from '@/features/beneficiaries/serverBeneficiaries'
import { createBeneficiaryMapStorage, recordKey } from './beneficiaryStorage'
import type { MutationOptions } from './apiClient'
import { assertAllowed } from './permissions'
import { signedInUser } from './session'

export interface StatusChange {
  id: string
  date: string
  from: BeneficiaryStatus | null
  to: BeneficiaryStatus
  staff: string
  note?: string
  /** The moment it was entered, when known; `date` is the day it took effect. */
  recordedAt?: string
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

const storage = createBeneficiaryMapStorage<StatusChange[]>(STORAGE_KEY)

const readStored = (): StoredStatusMap => storage.read()

const writeStored = (map: StoredStatusMap) => storage.write(map)

function clearStatusHistory() {
  storage.clear()
}

/** Wipes the whole store: a settings reset, limited to system admins and technical operators. */
export function resetStatusHistory() {
  assertAllowed(signedInUser, 'settings.reset', { grantExpiresAt: signedInUser.grantExpiresAt })
  clearStatusHistory()
}

/** Permanently removes one beneficiary's data, as part of deleting the archived beneficiary. */
export function purgeStatusHistory(beneficiaryId: string) {
  assertAllowed(signedInUser, 'beneficiary.delete', beneficiaryContext(beneficiaryId))
  const id = recordKey(beneficiaryId)
  const all = readStored()
  if (!id || !hasOwn(all, id)) return
  delete all[id]
  writeStored(all)
}

registerMockReset('statusHistory', clearStatusHistory)

let statusSeq = 0

/** Refuses a change this browser cannot keep, and returns the key it would be kept under. */
function assertRecordable(beneficiaryId: string, change: Pick<StatusChange, 'from' | 'to' | 'date'>): string {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const id = assertLocalRecordWritable(beneficiaryId, 'This beneficiary is archived. Restore them before recording changes.')
  if (!(beneficiaryStatuses as readonly string[]).includes(change.to)) {
    throw new UserFacingError('Choose a valid beneficiary status.')
  }
  if (change.from !== null && change.from === change.to) {
    throw new UserFacingError('Choose a different status to record a change.')
  }
  if (!partsOfIso(change.date)) {
    throw new UserFacingError('Enter a valid effective date (YYYY-MM-DD).')
  }
  return id
}

export function recordStatusChange(
  beneficiaryId: string,
  change: Omit<StatusChange, 'id' | 'recordedAt'>,
): StatusChange {
  const id = assertRecordable(beneficiaryId, change)
  statusSeq += 1
  const entry: StatusChange = {
    ...change,
    recordedAt: new Date().toISOString(),
    id: `${id}-status-${Date.now()}-${statusSeq}`,
  }
  const all = readStored()
  const prev = hasOwn(all, id) && Array.isArray(all[id]) ? all[id] : []
  all[id] = [entry, ...prev]
  writeStored(all)
  return entry
}

/** Changes the status and keeps the date and reason with it. */
export async function changeBeneficiaryStatus(
  beneficiary: BeneficiarySummary,
  change: { status: BeneficiaryStatus; date: string; reason: string },
  options?: MutationOptions,
): Promise<void> {
  if (isServerApiMode) {
    assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiary.id))
    beneficiaryStore.remember([
      await changeStatus(beneficiary.id, beneficiary.version, { status: change.status, effectiveOn: change.date, note: change.reason }, options),
    ])
    return
  }
  const entry = { from: beneficiary.status, to: change.status, date: change.date, staff: signedInUser.name, note: change.reason || undefined }
  // Checked first, so a refusal never leaves a new status without its date and reason
  assertRecordable(beneficiary.id, entry)
  await updateBeneficiary(beneficiary.id, beneficiary.version, { status: change.status })
  recordStatusChange(beneficiary.id, entry)
}

/** Saves edited details. A new status joins the history here; the server keeps its own. */
export async function saveBeneficiaryDetails(
  beneficiary: BeneficiarySummary,
  changes: Partial<BeneficiaryInput>,
  options?: BeneficiaryUpdateOptions,
): Promise<BeneficiarySummary> {
  const saved = await updateBeneficiary(beneficiary.id, beneficiary.version, changes, { opened: beneficiary, ...options })
  if (!isApiMode && saved.status !== beneficiary.status) {
    recordStatusChange(beneficiary.id, { from: beneficiary.status, to: saved.status, date: orgTodayIso(), staff: signedInUser.name })
  }
  return saved
}

export interface PlacedStatusChange {
  change: StatusChange
  placedOn: string
}

/**
 * Where each change belongs among dated events. Each one starts from the status the one before it left,
 * so a change entered late with an earlier date stays above the change it followed.
 * Takes and returns the last recorded first.
 */
export function placeStatusChanges(changes: readonly StatusChange[]): PlacedStatusChange[] {
  let latest = ''
  return changes
    .toReversed()
    .map((change) => {
      if (change.date > latest) latest = change.date
      return { change, placedOn: latest }
    })
    .toReversed()
}

/** Changes made in this browser to records the reader may see, the last recorded first, without the seeded history. */
export function listRecordedStatusChanges(): (PlacedStatusChange & { beneficiaryId: string })[] {
  const recordedAt = ({ change, placedOn }: PlacedStatusChange) => change.recordedAt ?? placedOn
  return Object.entries(readStored())
    .flatMap(([beneficiaryId, changes]) =>
      Array.isArray(changes) && canReadBeneficiaryRecords(beneficiaryId)
        ? placeStatusChanges(changes).map((placed) => ({ beneficiaryId, ...placed }))
        : [],
    )
    .sort((a, b) => recordedAt(b).localeCompare(recordedAt(a)))
}

/** Every change, the last recorded first, as the server returns them. */
export async function fetchStatusHistory(beneficiaryId: string, signal?: AbortSignal): Promise<StatusChange[]> {
  if (!canReadBeneficiaryRecords(beneficiaryId)) return []
  const id = recordKey(beneficiaryId)
  if (!id) return []
  if (isServerApiMode) return fetchServerStatusHistory(id, signal)
  // The seeded history describes demo records only; against the real API it would be invented
  const seeds = !isApiMode && hasOwn(history, id) ? history[id] : []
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
  return [...recorded, ...seeded]
}
