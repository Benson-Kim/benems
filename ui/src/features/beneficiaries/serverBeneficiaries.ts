import { serverRequest, type AsyncStore, type MutationOptions } from '@/lib/apiClient'
import type { BirthDetails } from './born'
import type { BeneficiaryListQuery, BeneficiaryStage, BeneficiarySummary, Page } from '@/lib/beneficiaryList'
import type { BeneficiaryStatus } from '@/lib/beneficiaryStatus'
import { UserFacingError, errorText } from '@/lib/errors'
import type { EnrolmentState, GraduateDetails } from '@/lib/graduateRecords'
import { rememberOwnGraduate } from '@/features/portal/ownGraduate'
import { canAccessSection } from '@/lib/permissions'
import { PAGE_LIMIT, displayDay, filled, getAll, getPage, initialsOf, localDay, seg, withQuery, type CursorPage } from '@/lib/serverRecords'
import { schoolIdFor, findSchool } from '@/features/schools/serverSchools'
import { signedInUser } from '@/lib/session'
import { registerSessionTeardown } from '@/lib/sessionTeardown'
import type { StatusChange } from '@/lib/statusHistory'
import { NotFoundError } from '@/lib/storeTypes'

export interface BeneficiaryRow {
  id: string
  kh_code: string
  full_name: string
  stage: BeneficiaryStage
  status: BeneficiaryStatus
  school_id: string
  school_name: string
  level: string
  county: string
  case_owner: string
  last_contact_on: string | null
  birth_details: BirthDetails
  version: number
  archived_at: string | null
  archive_reason: string
}

interface OwnBeneficiaryRow {
  id: string
  kh_code: string
  full_name: string
  stage: BeneficiaryStage
  school_name: string
  level: string
  county: string
}

interface GraduateProfileRow {
  kcse_year: number | null
  enrolments: { institution: string; programme?: string; status?: string }[]
  follow_up_reason: string
  follow_up_owner_id: string | null
  updated_at: string
}

interface StatusRow {
  id: string
  from_status: BeneficiaryStatus | null
  to_status: BeneficiaryStatus
  effective_on: string
  note: string
  changed_by_name: string
  created_at: string
}

export interface MergeRow {
  id: string
  status: string
  reason: string
  requested_by_id: string
  created_at: string
  source: { id: string; kh_code: string; full_name: string; version: number }
  target: { id: string; kh_code: string; full_name: string; version: number }
}

export const NO_CONTACT = 'No contact yet'

export const toSummary = (row: BeneficiaryRow): BeneficiarySummary => ({
  id: row.id,
  code: row.kh_code,
  version: row.version,
  archivedAt: row.archived_at,
  archiveReason: filled(row.archive_reason),
  stage: row.stage,
  name: row.full_name,
  initials: initialsOf(row.full_name),
  school: row.school_name,
  level: row.level,
  county: row.county,
  caseOwner: row.case_owner,
  status: row.status,
  lastContact: displayDay(row.last_contact_on) || NO_CONTACT,
  birthDetails: row.birth_details,
})

/** A graduate sees their own record without its staff fields, so those keep neutral values. */
const toOwnSummary = (row: OwnBeneficiaryRow): BeneficiarySummary => ({
  id: row.id,
  code: row.kh_code,
  version: 1,
  archivedAt: null,
  stage: row.stage,
  name: row.full_name,
  initials: initialsOf(row.full_name),
  school: row.school_name,
  level: row.level,
  county: row.county,
  caseOwner: '',
  status: 'Active',
  lastContact: '',
})

const enrolmentStates: Readonly<Record<string, EnrolmentState>> = {
  planned: 'Planned',
  active: 'Active',
  'on hold': 'On Hold',
  completed: 'Completed',
  withdrawn: 'Withdrawn',
}

const toGraduateDetails = (row: GraduateProfileRow): GraduateDetails => ({
  kcseYear: row.kcse_year,
  enrolments: row.enrolments.map((e) => ({
    course: e.programme ?? '',
    institution: e.institution,
    state: enrolmentStates[(e.status ?? '').trim().toLowerCase()] ?? 'Active',
    lastUpdate: null,
  })),
  followUp: row.follow_up_reason && row.follow_up_owner_id ? { reason: row.follow_up_reason, ownerId: row.follow_up_owner_id } : null,
  editorId: null,
  editedOn: localDay(row.updated_at) || null,
})

const orNull = async <T>(read: Promise<T>): Promise<T | null> => {
  try {
    return await read
  } catch (err) {
    if (err instanceof NotFoundError) return null
    throw err
  }
}

const OWN_RECORD_ROLES = new Set(['Graduate', 'Selected graduate facilitator'])

/** The graduate record linked to the signed-in account, whatever their role. */
export async function fetchOwnRecord(signal?: AbortSignal): Promise<BeneficiarySummary | null> {
  const row = await orNull(serverRequest<OwnBeneficiaryRow>('/me/beneficiary', { signal }))
  // The portal opens for graduates only, and an account can be linked at any stage.
  rememberOwnGraduate(row?.stage === 'Graduate' ? { id: row.id, name: row.full_name } : null)
  return row && toOwnSummary(row)
}

const path = (id: string) => `/beneficiaries/${seg(id)}`

interface Details {
  full_name?: string
  stage?: BeneficiaryStage
  school_id?: string
  level?: string
  county?: string
  case_owner?: string
  date_of_birth?: string | null
  birth_year?: number | null
}

async function detailsOf(changes: Partial<BeneficiarySummary>): Promise<Details> {
  const body: Details = {}
  if (changes.name !== undefined) body.full_name = changes.name
  if (changes.stage !== undefined) body.stage = changes.stage
  if (changes.school !== undefined) body.school_id = await schoolIdFor(changes.school)
  if (changes.level !== undefined) body.level = changes.level
  if (changes.county !== undefined) body.county = changes.county
  if (changes.caseOwner !== undefined) body.case_owner = changes.caseOwner
  // Both, so a year alone also replaces a date that was wrong
  if (changes.born) Object.assign(body, { date_of_birth: changes.born.date, birth_year: changes.born.year })
  return body
}

export interface StatusDetails {
  status: BeneficiaryStatus
  effectiveOn?: string
  note?: string
}

export async function changeStatus(id: string, version: number, change: StatusDetails, options?: MutationOptions): Promise<BeneficiarySummary> {
  const body = { status: change.status, effective_on: change.effectiveOn ?? null, note: change.note ?? '' }
  return toSummary(await serverRequest<BeneficiaryRow>(`${path(id)}/status`, { method: 'POST', version, body, idempotencyKey: options?.idempotencyKey }))
}

/** The details are on the server but the status is not, or nobody knows whether it is. `saved` is the version the next attempt must build on. */
export class StatusNotSavedError extends UserFacingError {
  readonly saved: BeneficiarySummary

  constructor(saved: BeneficiarySummary, cause: unknown) {
    const isUnsure = cause instanceof UserFacingError && cause.unsure
    super(
      isUnsure
        ? 'The other details were saved. The server did not answer about the status, so it may or may not have been saved. Save again without changing anything: it will not be saved twice.'
        : `The other details were saved, but the status was not. ${errorText(cause, 'Try saving again.')}`,
      { unsure: isUnsure },
    )
    this.saved = saved
  }
}

export const serverBeneficiaryStore: AsyncStore<BeneficiarySummary> = {
  /** Only the first page: every row is a sensitive read, and the list page searches the server itself. */
  list: async (_params, signal) => {
    if (OWN_RECORD_ROLES.has(signedInUser.role)) {
      const own = await fetchOwnRecord(signal)
      return own ? [own] : []
    }
    if (!canAccessSection(signedInUser, 'Beneficiaries') && !canAccessSection(signedInUser, 'Education')) return []
    return (await getPage<BeneficiaryRow>('/beneficiaries', { limit: PAGE_LIMIT }, signal)).items.map(toSummary)
  },

  get: async (id, signal) => {
    if (OWN_RECORD_ROLES.has(signedInUser.role)) {
      const own = await fetchOwnRecord(signal)
      return own?.id === id.trim() ? own : null
    }
    const row = await orNull(serverRequest<BeneficiaryRow>(path(id), { signal }))
    if (!row) return null
    if (row.stage !== 'Graduate') return toSummary(row)
    const profile = await orNull(serverRequest<GraduateProfileRow>(`/education/${seg(row.id)}/graduate-profile`, { signal }))
    return { ...toSummary(row), graduate: profile ? toGraduateDetails(profile) : undefined }
  },

  create: async (draft, _id, options) => {
    const body = { ...(await detailsOf(draft)), status: draft.status }
    return toSummary(await serverRequest<BeneficiaryRow>('/beneficiaries', { method: 'POST', body, idempotencyKey: options?.idempotencyKey }))
  },

  /**
   * The server keeps a dated history of statuses, so a new status is its own request after the other
   * details. Both carry one key: the server tells them apart by address.
   */
  update: async (id, version, changes, options?: MutationOptions) => {
    const body = await detailsOf(changes)
    let saved: BeneficiarySummary | null = null
    if (Object.keys(body).length > 0) {
      saved = toSummary(await serverRequest<BeneficiaryRow>(path(id), { method: 'PATCH', version, body, idempotencyKey: options?.idempotencyKey }))
    }
    if (changes.status !== undefined) {
      try {
        return await changeStatus(id, saved?.version ?? version, { status: changes.status }, options)
      } catch (err) {
        // With the birth date, so the next try does not send it again
        throw saved ? new StatusNotSavedError({ ...saved, born: changes.born }, err) : err
      }
    }
    if (!saved) throw new UserFacingError('There is nothing to save.')
    return saved
  },

  archive: async (id, version, reason, options) =>
    toSummary(await serverRequest<BeneficiaryRow>(`${path(id)}/archive`, { method: 'POST', version, body: { reason }, idempotencyKey: options?.idempotencyKey })),

  restore: async (id, version, options) =>
    toSummary(await serverRequest<BeneficiaryRow>(`${path(id)}/restore`, { method: 'POST', version, body: {}, idempotencyKey: options?.idempotencyKey })),

  remove: async () => {
    throw new UserFacingError('Beneficiary records cannot be deleted. Keep this one archived instead.')
  },
}

/** How many of the first matches a picker offers. Each one is a read of someone's record. */
const MATCH_LIMIT = 10

/** The first current records whose name or code contains `text`. */
export async function searchServerBeneficiaries(text: string, stage?: BeneficiaryStage, signal?: AbortSignal): Promise<BeneficiarySummary[]> {
  const page = await getPage<BeneficiaryRow>('/beneficiaries', { search: text.trim(), stage, limit: MATCH_LIMIT }, signal)
  return page.items.map(toSummary)
}

/** The graduates offered for a staff preview. One page only: each row is a read of someone's record. */
export async function fetchServerGraduates(signal?: AbortSignal): Promise<BeneficiarySummary[]> {
  const page = await getPage<BeneficiaryRow>('/beneficiaries', { stage: 'Graduate', limit: PAGE_LIMIT }, signal)
  return page.items.map(toSummary)
}

/** Every page fetched on the way to an unvisited one is read in full, so a far-off page number stops short. */
const MAX_STEPS = 5

/** `cursors.get(filters)[n]` opens page n + 1 of that list; null opens the first page. */
const cursors = new Map<string, (string | null)[]>()

registerSessionTeardown('beneficiary-pages', () => cursors.clear())

/**
 * The server pages by cursor and does not count the matches. `total` is what is known so far, with
 * one more when another page follows, and `more` says that it is only a lower bound.
 */
export async function fetchServerBeneficiaries(query: BeneficiaryListQuery, signal?: AbortSignal): Promise<Page<BeneficiarySummary>> {
  const pageSize = Math.min(PAGE_LIMIT, Math.max(1, Math.floor(query.pageSize) || 1))
  const wanted = Math.max(1, Math.floor(query.page) || 1)
  const school = query.school === 'all' ? null : await findSchool(query.school, { orArchived: true, signal })
  if (query.school !== 'all' && !school) return { rows: [], total: 0 }
  const filters = {
    search: query.search.trim(),
    stage: query.stage === 'all' ? null : query.stage,
    status: query.status === 'all' ? null : query.status,
    school_id: school?.id,
    archived: query.archived,
    limit: pageSize,
  }
  const key = withQuery('', filters)
  const known = (wanted > 1 && cursors.get(key)) || [null]
  cursors.set(key, known)

  let index = Math.min(wanted, known.length) - 1
  const last = Math.min(wanted - 1, index + MAX_STEPS)
  for (;;) {
    const page: CursorPage<BeneficiaryRow> = await getPage<BeneficiaryRow>('/beneficiaries', { ...filters, cursor: known[index] }, signal)
    const more = page.next_cursor !== null
    known.length = index + 1
    if (more) known.push(page.next_cursor)
    if (!more || index === last) {
      return { rows: page.items.map(toSummary), total: index * pageSize + page.items.length + (more ? 1 : 0), more }
    }
    index += 1
  }
}

export async function fetchServerStatusHistory(beneficiaryId: string, signal?: AbortSignal): Promise<StatusChange[]> {
  const rows = await getAll<StatusRow>(`${path(beneficiaryId)}/status`, {}, signal)
  return rows.map((row) => ({
    id: row.id,
    date: row.effective_on,
    from: row.from_status,
    to: row.to_status,
    staff: row.changed_by_name,
    note: filled(row.note),
    recordedAt: row.created_at,
  }))
}

/** Asks for the record with code `duplicateCode` to be merged into `target`. Someone else decides it. */
export async function requestServerMerge(
  target: BeneficiarySummary,
  duplicateCode: string,
  reason: string,
  idempotencyKey?: string,
): Promise<MergeRow> {
  const code = duplicateCode.trim().toUpperCase()
  const matches = await getPage<BeneficiaryRow>('/beneficiaries', { search: code, limit: PAGE_LIMIT })
  const duplicate = matches.items.find((row) => row.kh_code.toUpperCase() === code)
  if (!duplicate) throw new UserFacingError(`No current record with the code ${code} is open to you. Check the code.`)
  return serverRequest<MergeRow>(`${path(duplicate.id)}/merge-requests`, {
    method: 'POST',
    idempotencyKey,
    body: { target_id: target.id, source_version: duplicate.version, target_version: target.version, reason },
  })
}
