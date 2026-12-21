import { beneficiaryStatuses, type BeneficiaryStatus } from './beneficiaryStatus'
import { todayIso } from './dates'
import { graduateSeeds, noGraduateDetails, type GraduateDetails, type GraduateSeed } from './graduateRecords'
import { lookup } from './mockLookup'
import { createMockStore, type Draft, type StoredRecord } from './mockStore'
import { schoolNames, schools } from './schoolDirectory'
import { signedInUser } from './session'
import { applySort, type SortState, type SortValue } from './sort'

export const beneficiaryStages = ['Secondary student', 'College student', 'Graduate'] as const
export type BeneficiaryStage = (typeof beneficiaryStages)[number]

export interface BeneficiarySummary extends StoredRecord {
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
  const used = [...taken].flatMap((id) => (id.startsWith(prefix) ? [Number(id.slice(prefix.length))] : []))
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
})

export const currentBeneficiaries = () => beneficiaryStore.list().filter((b) => !b.archivedAt)

export const graduateBeneficiaries = () => beneficiaryStore.list().filter((b) => b.stage === 'Graduate')

export const collegeBeneficiaries = () => currentBeneficiaries().filter((b) => b.stage === 'College student')

export type BeneficiaryInput = Omit<Draft<BeneficiarySummary>, 'initials'>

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
    ? { graduate: { ...(graduate ?? noGraduateDetails), editorId: signedInUser.memberId, editedOn: todayIso() } }
    : {}

export async function createBeneficiary(input: BeneficiaryInput) {
  return beneficiaryStore.create({ ...withInitials(input), ...editStamp(input.stage, input.graduate) } as Draft<BeneficiarySummary>)
}

export async function updateBeneficiary(id: string, version: number, changes: Partial<BeneficiaryInput>) {
  const current = beneficiaryStore.get(id)
  const stamp = editStamp(changes.stage ?? current?.stage, changes.graduate ?? current?.graduate)
  return beneficiaryStore.update(id, version, { ...withInitials(changes), ...stamp })
}

export async function archiveBeneficiary(id: string, version: number, reason: string) {
  return beneficiaryStore.archive(id, version, reason)
}

export async function restoreBeneficiary(id: string, version: number) {
  return beneficiaryStore.restore(id, version)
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
  const filters: BeneficiaryListFilters = {
    search: params.get('search') ?? '',
    stage: oneOf(params.get('stage'), beneficiaryStages),
    status: oneOf(params.get('status'), beneficiaryStatuses),
    school: oneOf(params.get('school'), beneficiarySchools),
    archived: params.get('view') === 'archived',
  }
  return { filters, page: Number.isInteger(page) && page > 1 ? page : 1 }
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

export const beneficiariesAtSchool = (school: string) =>
  `/beneficiaries?${beneficiaryListParams({ search: '', stage: 'all', status: 'all', school, archived: false })}`

export async function fetchBeneficiary(id: string): Promise<BeneficiarySummary | null> {
  return beneficiaryStore.get(id)
}

/** The columns the list can be sorted by, keyed as the table's sortKey */
const beneficiarySortValues: Record<string, ((b: BeneficiarySummary) => SortValue) | undefined> = {
  name: (b) => b.name,
  school: (b) => b.school,
  caseOwner: (b) => b.caseOwner,
  status: (b) => b.status,
}

export async function fetchBeneficiaries(query: BeneficiaryListQuery): Promise<Page<BeneficiarySummary>> {
  const term = query.search.trim().toLowerCase()
  const source = query.archived ? beneficiaryStore.list().filter((b) => b.archivedAt) : currentBeneficiaries()
  const matches = source.filter(
    (b) =>
      (query.stage === 'all' || b.stage === query.stage) &&
      (query.status === 'all' || b.status === query.status) &&
      (query.school === 'all' || b.school === query.school) &&
      (!term || b.name.toLowerCase().includes(term) || b.id.toLowerCase().includes(term)),
  )
  const ordered = applySort(matches, query.sort, beneficiarySortValues)
  const start = (query.page - 1) * query.pageSize
  return { rows: ordered.slice(start, start + query.pageSize), total: matches.length }
}
