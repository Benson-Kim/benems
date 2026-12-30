import type { MutationOptions } from './apiClient'
import type { BirthDetails, Born } from '@/features/beneficiaries/born'
import { beneficiaryStatuses, type BeneficiaryStatus } from './beneficiaryStatus'
import { isoOfDisplay, localTodayIso } from './dates'
import { UserFacingError } from './errors'
import { graduateSeeds, noGraduateDetails, type GraduateDetails, type GraduateSeed } from './graduateRecords'
import { lookup } from './mockLookup'
import { useSyncExternalStore } from 'react'
import { ConflictError, createMockStore, type Draft, type StoredRecord } from './mockStore'
import { actorHasOrgScope, assertAllowed, canAccessSection, isSchoolInActorScope, type AuthorizationContext } from './permissions'
import { schoolNames, schools } from './schoolDirectory'
import { NO_CONTACT, StatusNotSavedError, fetchServerBeneficiaries, serverBeneficiaryStore } from '@/features/beneficiaries/serverBeneficiaries'
import { isSameBirth } from '@/features/beneficiaries/born'
import { isServerApiMode } from './apiMode'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'

export const beneficiaryStages = ['Secondary student', 'College student', 'Graduate'] as const
export type BeneficiaryStage = (typeof beneficiaryStages)[number]

export interface BeneficiarySummary extends StoredRecord {
  /** The code people quote for this record, where it differs from the id. */
  code?: string
  stage: BeneficiaryStage
  name: string
  initials: string
  school: string
  level: string
  county: string
  caseOwner: string
  status: BeneficiaryStatus
  lastContact: string
  graduate?: GraduateDetails
  /** Whether the server knows when this person was born. It shows the date itself only to those who confirm ages. */
  birthDetails?: BirthDetails
  /** Goes to the server with a change, and never comes back. */
  born?: Born
}

export interface BeneficiaryListQuery {
  search: string
  stage: BeneficiaryStage | 'all'
  status: BeneficiaryStatus | 'all'
  school: string
  archived: boolean
  page: number
  pageSize: number
  /** the whole list is ordered before it is paged */
  sort?: SortState | null
}

export interface Page<T> {
  rows: T[]
  total: number
  /** `total` is only a lower bound: the list goes on and the server does not count it. */
  more?: boolean
}

/** What to show a person as this record's identifier. */
export const beneficiaryCode = (b: Pick<BeneficiarySummary, 'id' | 'code'>): string => b.code ?? b.id

/** Empty for people nobody has reached yet, which sorts before every real date. */
export const lastContactIso = ({ lastContact }: Pick<BeneficiarySummary, 'lastContact'>): string => isoOfDisplay(lastContact) ?? ''

/** Contacts can be logged late, so an older one leaves the newer date on the record alone. */
export const isLaterContact = (beneficiary: Pick<BeneficiarySummary, 'lastContact'>, dateIso: string): boolean =>
  dateIso > lastContactIso(beneficiary)

export const lastContactDay = ({ lastContact }: Pick<BeneficiarySummary, 'lastContact'>): string => lastContact || NO_CONTACT

export const lastContactText = (beneficiary: Pick<BeneficiarySummary, 'lastContact'>): string => {
  const day = lastContactDay(beneficiary)
  return day === NO_CONTACT ? NO_CONTACT : `Last contact ${day}`
}

type BeneficiarySeed = Omit<BeneficiarySummary, keyof StoredRecord | 'stage'> & { id: string }

const seeds: readonly BeneficiarySeed[] = [
  { id: 'BEN-2025-000123', name: 'John Kamau', initials: 'JK', school: 'Muthara Mixed Day (MMDSS)', level: 'Form 2', county: 'Kiambu', caseOwner: 'Grace Wanjiku', status: 'Active', lastContact: '18 Apr 2025' },
  { id: 'BEN-2025-000124', name: 'Mercy Achieng', initials: 'MA', school: 'Kaaga Girls', level: 'Form 3', county: 'Kisumu', caseOwner: 'Daniel Otieno', status: 'Active', lastContact: '22 Apr 2025' },
  { id: 'BEN-2025-000131', name: 'Brian Mutua', initials: 'BM', school: 'Kaaga Boys', level: 'Form 1', county: 'Machakos', caseOwner: 'Grace Wanjiku', status: 'Needs Follow-up', lastContact: '02 Mar 2025' },
  { id: 'BEN-2024-000087', name: 'Faith Njeri', initials: 'FN', school: 'Muthara Mixed Day (MMDSS)', level: 'Form 4', county: 'Kiambu', caseOwner: 'Esther Mwangi', status: 'Active', lastContact: '15 Apr 2025' },
  { id: 'BEN-2024-000092', name: 'Kevin Ochieng', initials: 'KO', school: 'Muthara Mixed Day (MMDSS)', level: 'Form 2', county: 'Kisumu', caseOwner: 'Daniel Otieno', status: 'On Hold', lastContact: '28 Jan 2025' },
  { id: 'BEN-2023-000045', name: 'Sharon Wambui', initials: 'SW', school: 'Bishop Lawi Imathiu Secondary School', level: 'Completed', county: 'Murang\'a', caseOwner: 'Esther Mwangi', status: 'Graduated Secondary', lastContact: '10 Dec 2024' },
  { id: 'BEN-2025-000140', name: 'Dennis Kiprop', initials: 'DK', school: 'Bishop Lawi Imathiu Secondary School', level: 'Form 1', county: 'Uasin Gishu', caseOwner: 'Samuel Kiptoo', status: 'Awaiting Placement', lastContact: '05 Apr 2025' },
  { id: 'BEN-2024-000101', name: 'Lucy Nyambura', initials: 'LN', school: 'Bishop Lawi Imathiu Secondary School', level: 'Form 3', county: 'Kiambu', caseOwner: 'Grace Wanjiku', status: 'Active', lastContact: '11 Apr 2025' },
  { id: 'BEN-2023-000052', name: 'Collins Wekesa', initials: 'CW', school: 'Kaaga Boys', level: 'Form 4', county: 'Bungoma', caseOwner: 'Samuel Kiptoo', status: 'Transferred', lastContact: '20 Feb 2025' },
  { id: 'BEN-2024-000110', name: 'Ann Chebet', initials: 'AC', school: 'Bishop Lawi Imathiu Secondary School', level: 'Form 2', county: 'Uasin Gishu', caseOwner: 'Samuel Kiptoo', status: 'Active', lastContact: '19 Apr 2025' },
  { id: 'BEN-2022-000018', name: 'Peter Maina', initials: 'PM', school: 'Kaaga Boys', level: 'Form 4', county: 'Machakos', caseOwner: 'Esther Mwangi', status: 'Inactive', lastContact: '14 Aug 2024' },
  { id: 'BEN-2025-000152', name: 'Joyce Atieno', initials: 'JA', school: 'Kaaga Girls', level: 'Form 1', county: 'Kisumu', caseOwner: 'Daniel Otieno', status: 'Needs Follow-up', lastContact: '01 Apr 2025' },
  { id: 'BEN-2024-000115', name: 'Samuel Njoroge', initials: 'SN', school: 'Muthara Mixed Day (MMDSS)', level: 'Form 3', county: 'Kiambu', caseOwner: 'Grace Wanjiku', status: 'Active', lastContact: '17 Apr 2025' },
  { id: 'BEN-2025-000158', name: 'Esther Wanjala', initials: 'EW', school: 'Kaaga Girls', level: 'Form 1', county: 'Bungoma', caseOwner: 'Samuel Kiptoo', status: 'Active', lastContact: '21 Apr 2025' },
]

export const beneficiaryColleges = [
  'Meru University of Science and Technology',
  'Kenyatta University',
  'Kenya Medical Training College, Meru',
  'Meru National Polytechnic',
] as const

export const collegeLevels = ['Year 1', 'Year 2', 'Year 3', 'Year 4', 'Final year'] as const

const collegeSeeds: readonly BeneficiarySeed[] = [
  { id: 'BEN-2022-000201', name: 'Ruth Kendi', initials: 'RK', school: beneficiaryColleges[0], level: 'Year 2', county: 'Meru', caseOwner: 'Esther Mwangi', status: 'Active', lastContact: '09 Apr 2025' },
  { id: 'BEN-2021-000202', name: 'Moses Mwenda', initials: 'MM', school: beneficiaryColleges[1], level: 'Year 3', county: 'Meru', caseOwner: 'Grace Wanjiku', status: 'Active', lastContact: '12 Apr 2025' },
  { id: 'BEN-2022-000203', name: 'Purity Karimi', initials: 'PK', school: beneficiaryColleges[2], level: 'Year 1', county: 'Tharaka-Nithi', caseOwner: 'Samuel Kiptoo', status: 'Needs Follow-up', lastContact: '27 Mar 2025' },
  { id: 'BEN-2021-000204', name: 'Eric Gitonga', initials: 'EG', school: beneficiaryColleges[3], level: 'Final year', county: 'Meru', caseOwner: 'Daniel Otieno', status: 'Active', lastContact: '16 Apr 2025' },
]

function nextBeneficiaryId(taken: ReadonlySet<string>) {
  const prefix = `BEN-${new Date().getFullYear()}-`
  const used = [...taken].flatMap((id) => {
    if (!id.startsWith(prefix)) return []
    const num = Number(id.slice(prefix.length))
    return Number.isFinite(num) && num >= 0 ? [num] : []
  })
  return prefix + String(Math.max(0, ...used) + 1).padStart(6, '0')
}

const schoolNamesById: ReadonlyMap<string, string> = new Map(schools.map((s) => [s.id, s.name]))

const fromGraduateSeed = ({ id, name, initials, schoolId, archived, version, ...graduate }: GraduateSeed): BeneficiarySummary => ({
  id,
  stage: 'Graduate',
  name,
  initials,
  school: lookup(schoolNamesById, schoolId),
  level: 'Completed',
  county: '',
  caseOwner: '',
  status: 'Graduated Secondary',
  lastContact: '',
  graduate,
  version,
  archivedAt: archived ? graduate.editedOn : null,
})

export const beneficiaryStore = createMockStore<BeneficiarySummary>({
  key: 'beneficiaries',
  revision: 5,
  seed: [
    ...seeds.map((seed): BeneficiarySummary => ({ ...seed, stage: 'Secondary student', version: 1, archivedAt: null })),
    ...collegeSeeds.map((seed): BeneficiarySummary => ({ ...seed, stage: 'College student', version: 1, archivedAt: null })),
    ...graduateSeeds.map(fromGraduateSeed),
  ],
  nextId: nextBeneficiaryId,
  serverStore: serverBeneficiaryStore,
  serverListIsPartial: true,
})

export const useBeneficiaries = (): readonly BeneficiarySummary[] =>
  useSyncExternalStore(beneficiaryStore.subscribe, beneficiaryStore.list, beneficiaryStore.list)

export const currentBeneficiaries = () => beneficiaryStore.list().filter((b) => !b.archivedAt)

export const graduateBeneficiaries = () => beneficiaryStore.list().filter((b) => b.stage === 'Graduate')

export type BeneficiaryInput = Omit<Draft<BeneficiarySummary>, 'initials' | 'birthDetails'>

const initialsOf = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join('')

const withInitials = <T extends Partial<BeneficiaryInput>>(input: T) =>
  input.name === undefined ? input : { ...input, name: input.name.trim(), initials: initialsOf(input.name) }

const editStamp = (stage: BeneficiaryStage | undefined, graduate: GraduateDetails | undefined) =>
  stage === 'Graduate'
    ? { graduate: { ...(graduate ?? noGraduateDetails), editorId: signedInUser.memberId, editedOn: localTodayIso() } }
    : { graduate: undefined }

function trimTextFields<T extends Partial<BeneficiaryInput>>(input: T): T {
  const next = { ...input }
  if (next.school !== undefined) next.school = next.school.trim()
  if (next.level !== undefined) next.level = next.level.trim()
  if (next.county !== undefined) next.county = next.county.trim()
  if (next.caseOwner !== undefined) next.caseOwner = next.caseOwner.trim()
  return next
}

/**
 * Authorization context for a record at a school, plus grant expiry. A record with no school (or
 * one this session does not know) needs organization scope, so a school-scoped person can never
 * act on it or move a record out of every school.
 */
export function schoolAuthContext(schoolName?: string | null): AuthorizationContext {
  const school = typeof schoolName === 'string' ? schoolName.trim() : ''
  return {
    requiredScope: school ? { kind: 'SCHOOL' as const, schoolName: school } : { kind: 'ORGANIZATION' as const },
    grantExpiresAt: signedInUser.grantExpiresAt,
  }
}

/** Authorization context for a beneficiary, scoped to the school on their record. */
export function beneficiaryAuthContext(beneficiaryId?: string): AuthorizationContext {
  const id = beneficiaryId?.trim()
  return schoolAuthContext(id ? beneficiaryStore.get(id)?.school : null)
}

export async function createBeneficiary(input: BeneficiaryInput, options?: MutationOptions) {
  assertAllowed(signedInUser, 'beneficiary.edit', schoolAuthContext(input.school))
  if (!input.name.trim()) throw new UserFacingError('Enter a name for the beneficiary.')
  if (!(beneficiaryStages as readonly string[]).includes(input.stage)) {
    throw new UserFacingError('Choose a valid beneficiary stage.')
  }
  if (!(beneficiaryStatuses as readonly string[]).includes(input.status)) {
    throw new UserFacingError('Choose a valid beneficiary status.')
  }
  return beneficiaryStore.createAsync({
    ...withInitials(trimTextFields(input)),
    ...editStamp(input.stage, input.graduate),
  } as Draft<BeneficiarySummary>, options)
}

/** Only what differs, so saving a form does not record a status change or a transfer nobody made. */
function changedFields(current: Partial<BeneficiarySummary>, changes: Partial<BeneficiaryInput>): Partial<BeneficiaryInput> {
  const fields = ['name', 'stage', 'school', 'level', 'county', 'caseOwner', 'status'] as const
  const changed: Partial<BeneficiaryInput> = Object.fromEntries(fields.filter((f) => changes[f] !== undefined && changes[f] !== current[f]).map((f) => [f, changes[f]]))
  return changes.born && !isSameBirth(changes.born, current.born) ? { ...changed, born: changes.born } : changed
}

function assertValidChanges(changes: Partial<BeneficiaryInput>) {
  if (changes.name !== undefined && !changes.name.trim()) throw new UserFacingError('Enter a name for the beneficiary.')
  if (changes.stage !== undefined && !(beneficiaryStages as readonly string[]).includes(changes.stage)) {
    throw new UserFacingError('Choose a valid beneficiary stage.')
  }
  if (changes.status !== undefined && !(beneficiaryStatuses as readonly string[]).includes(changes.status)) {
    throw new UserFacingError('Choose a valid beneficiary status.')
  }
}

const archivedRefusal = 'This beneficiary is archived. Restore them before editing.'

export interface BeneficiaryUpdateOptions extends MutationOptions {
  /** The record as the person saw it, so a retry sends the same changes even if the list was refreshed meanwhile. */
  opened?: BeneficiarySummary
}

/** The version goes with the change, so the server decides whether the record is still as the person saw it. */
async function updateOnServer(id: string, version: number, changes: Partial<BeneficiaryInput>, { opened, idempotencyKey }: BeneficiaryUpdateOptions) {
  const known = opened ?? beneficiaryStore.get(id)
  if (known) {
    assertAllowed(signedInUser, 'beneficiary.edit', schoolAuthContext(known.school))
    if (known.archivedAt) throw new UserFacingError(archivedRefusal)
  }
  const changed = changedFields(known ?? {}, trimTextFields(changes))
  if (known && Object.keys(changed).length === 0) return known
  const { sessionEpoch } = signedInUser
  try {
    return await beneficiaryStore.updateAsync(id, version, changed, { idempotencyKey })
  } catch (err) {
    // The rows of an ended session must not come back into the store
    if (err instanceof StatusNotSavedError && signedInUser.sessionEpoch === sessionEpoch) beneficiaryStore.remember([{ ...err.saved, born: undefined }])
    throw err
  }
}

export async function updateBeneficiary(
  id: string,
  version: number,
  changes: Partial<BeneficiaryInput>,
  options: BeneficiaryUpdateOptions = {},
): Promise<BeneficiarySummary> {
  assertAllowed(signedInUser, 'beneficiary.edit', { grantExpiresAt: signedInUser.grantExpiresAt })
  // Moving a beneficiary needs scope over the destination school too
  if (changes.school !== undefined) assertAllowed(signedInUser, 'beneficiary.edit', schoolAuthContext(changes.school))
  if (isServerApiMode) {
    assertValidChanges(changes)
    return updateOnServer(id, version, changes, options)
  }
  const current = await beneficiaryStore.refreshOne(id)
  if (!current) throw new ConflictError(null)
  // Scope first: a stale version must not hand back a record from a school outside the actor's scope
  assertAllowed(signedInUser, 'beneficiary.edit', schoolAuthContext(current.school))
  if (current.version !== version) throw new ConflictError(current)
  if (current.archivedAt) throw new UserFacingError(archivedRefusal)
  assertValidChanges(changes)
  const nextStage = changes.stage ?? current.stage
  const stamp = editStamp(nextStage, changes.graduate ?? current.graduate)
  return beneficiaryStore.updateAsync(id, version, { ...withInitials(trimTextFields(changes)), ...stamp })
}

export async function archiveBeneficiary(id: string, version: number, reason: string, options?: MutationOptions) {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryAuthContext(id))
  const cleanReason = reason.trim()
  if (!cleanReason) throw new UserFacingError('Give a reason for archiving this beneficiary.')
  return beneficiaryStore.archiveAsync(id, version, cleanReason, options)
}

export async function restoreBeneficiary(id: string, version: number, options?: MutationOptions) {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryAuthContext(id))
  return beneficiaryStore.restoreAsync(id, version, options)
}

const distinct = (pick: (b: BeneficiarySeed) => string) => [...new Set(seeds.map(pick))].sort()
export const beneficiarySchools = schoolNames
export const beneficiaryCounties = distinct((b) => b.county)
export const beneficiaryLevels = ['Form 1', 'Form 2', 'Form 3', 'Form 4', 'Completed'] as const

export type BeneficiaryListFilters = Pick<BeneficiaryListQuery, 'search' | 'stage' | 'status' | 'school' | 'archived'>

const oneOf = <T extends string>(value: string | null, options: readonly T[]): T | 'all' =>
  options.find((option) => option === value) ?? 'all'

export function readBeneficiaryListParams(params: URLSearchParams) {
  const page = Number(params.get('page'))
  const stage = oneOf(params.get('stage'), beneficiaryStages)
  const allowedSchools: readonly string[] =
    stage === 'College student'
      ? beneficiaryColleges
      : stage === 'Secondary student'
        ? beneficiarySchools
        : [...beneficiarySchools, ...beneficiaryColleges]
  const filters: BeneficiaryListFilters = {
    search: params.get('search') ?? '',
    stage,
    status: oneOf(params.get('status'), beneficiaryStatuses),
    // The server knows the schools; an unknown one simply matches nobody
    school: isServerApiMode ? params.get('school')?.trim() || 'all' : oneOf(params.get('school'), allowedSchools),
    archived: params.get('view') === 'archived',
  }
  return { filters, page: Number.isSafeInteger(page) && page > 1 ? page : 1 }
}

export function beneficiaryListParams({ search, stage, status, school, archived }: BeneficiaryListFilters, page = 1) {
  const params = new URLSearchParams()
  if (search) params.set('search', search)
  if (stage !== 'all') params.set('stage', stage)
  if (status !== 'all') params.set('status', status)
  if (school !== 'all') params.set('school', school)
  if (archived) params.set('view', 'archived')
  if (page > 1) params.set('page', String(page))
  return params
}

export const beneficiariesAtSchool = (school: string) => {
  const qs = beneficiaryListParams({ search: '', stage: 'all', status: 'all', school: school.trim() || 'all', archived: false }).toString()
  return qs ? `/beneficiaries?${qs}` : '/beneficiaries'
}

/** Organization scope sees every beneficiary; anyone else only those at a school in their scope. */
export function isBeneficiaryInActorScope(beneficiary: Pick<BeneficiarySummary, 'school'>): boolean {
  return actorHasOrgScope(signedInUser) || isSchoolInActorScope(signedInUser, beneficiary.school)
}

export async function fetchBeneficiary(id: string, signal?: AbortSignal): Promise<BeneficiarySummary | null> {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) return null
  const trimmed = id.trim()
  if (!trimmed) return null
  const found = await beneficiaryStore.refreshOne(trimmed, signal)
  return found && isBeneficiaryInActorScope(found) ? found : null
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const beneficiarySortValues: Record<string, ((b: BeneficiarySummary) => SortValue) | undefined> = {
  name: (b) => b.name,
  school: (b) => b.school,
  caseOwner: (b) => b.caseOwner,
  status: (b) => b.status,
}

export async function fetchBeneficiaries(query: BeneficiaryListQuery, signal?: AbortSignal): Promise<Page<BeneficiarySummary>> {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) return { rows: [], total: 0 }
  if (isServerApiMode) {
    const page = await fetchServerBeneficiaries(query, signal)
    beneficiaryStore.remember(page.rows)
    return page
  }
  await beneficiaryStore.refresh()
  const term = query.search.trim().toLowerCase()
  const source = query.archived ? beneficiaryStore.list().filter((b) => b.archivedAt) : currentBeneficiaries()
  const matches = source.filter(
    (b) =>
      isBeneficiaryInActorScope(b) &&
      (query.stage === 'all' || b.stage === query.stage) &&
      (query.status === 'all' || b.status === query.status) &&
      (query.school === 'all' || b.school === query.school) &&
      (!term || b.name.toLowerCase().includes(term) || b.id.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, beneficiarySortValues)
  const pageSize = Math.max(1, Math.floor(query.pageSize) || 1)
  const page = Math.max(1, Math.floor(query.page) || 1)
  const start = (page - 1) * pageSize
  return { rows: ordered.slice(start, start + pageSize), total: matches.length }
}
