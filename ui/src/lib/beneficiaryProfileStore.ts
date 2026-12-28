import { useCallback, useMemo, useSyncExternalStore } from 'react'
import { BookOpen, CalendarDays, Home, MapPin, type LucideIcon } from 'lucide-react'
import { beneficiaryAuthContext, beneficiaryCode, beneficiaryStore, lastContactDay, type BeneficiarySummary } from './beneficiaryList'
import { UserFacingError } from './errors'
import { ownGraduateIdOf } from '@/features/portal/ownGraduate'
import { formatDate, localTodayIso, partsOfIso } from './dates'
import { registerMockReset } from './mockStore'
import { canReadBeneficiaryVia } from './authContext'
import { isApiMode, isServerApiMode } from './apiMode'
import { actorHasOrgScope, assertAllowed, can, canAccessSection, isSchoolInActorScope } from './permissions'
import { assertPortalGraduateWrite } from './portal'
import { signedInUser, useSignedInUser } from './session'
import { createBeneficiaryMapStorage, isDemoSeedBeneficiary, makeRecordId, recordKey } from './beneficiaryStorage'
import type { Doc, DocumentCategory } from './types'

export interface SupportCaseEntry {
  id: string
  caseType: string
  description: string
  createdBy: string
  createdAt: string
  status: 'Open' | 'Resolved'
}

export interface ContactLogEntry {
  id: string
  kind: 'call' | 'visit'
  date: string
  outcome: string
  successful: boolean
  summary: string
  recordedBy: string
}

export interface QueuedMessageEntry {
  id: string
  channel: 'sms' | 'email'
  subject: string
  body: string
  sentBy: string
  sentAt: string
}

export interface MergeRequestEntry {
  id: string
  duplicateId: string
  reason: string
  requestedBy: string
  requestedAt: string
}

export interface ProfileActivityLogEntry {
  id: string
  date: string
  title: string
  actor: string
  detail?: string
}

export interface BeneficiaryProfileState {
  documents: Doc[]
  supportCases: SupportCaseEntry[]
  contactLogs: ContactLogEntry[]
  queuedMessages: QueuedMessageEntry[]
  mergeRequests: MergeRequestEntry[]
  activities?: ProfileActivityLogEntry[]
}

const STORAGE_KEY = 'benems.beneficiaryProfile.v1'

const seedDocuments: Doc[] = [
  { id: '1', name: 'Admission Letter', category: 'Admission', uploadedBy: 'Grace Wanjiku', date: '15 Jan 2023', size: '245 KB' },
  { id: '2', name: 'Birth Certificate', category: 'Identity', uploadedBy: 'Grace Wanjiku', date: '22 Apr 2023', size: '512 KB' },
  { id: '3', name: 'Term 1 Report 2025', category: 'Academic', uploadedBy: 'Grace Wanjiku', date: '12 Apr 2025', size: '1.2 MB' },
  { id: '4', name: 'Student Photo', category: 'Identity', uploadedBy: 'Grace Wanjiku', date: '10 Jan 2024', size: '320 KB' },
  { id: '5', name: 'ID/Student Card', category: 'Identity', uploadedBy: 'Grace Wanjiku', date: '10 Jan 2024', size: '180 KB' },
  { id: '6', name: 'KCPE Result Slip', category: 'Academic', uploadedBy: 'Grace Wanjiku', date: '05 Jan 2023', size: '421 KB' },
  { id: '7', name: 'Medical Report', category: 'Health', uploadedBy: 'Peter Ndungu', date: '19 Mar 2024', size: '874 KB' },
  { id: '8', name: 'Guardian Consent Form', category: 'Other', uploadedBy: 'Grace Wanjiku', date: '15 Jan 2023', size: '96 KB' },
]

type StoreMap = Record<string, BeneficiaryProfileState>

const storage = createBeneficiaryMapStorage<BeneficiaryProfileState>(STORAGE_KEY)

function requireKey(beneficiaryId: string | undefined): string {
  const key = recordKey(beneficiaryId)
  if (!key) throw new UserFacingError('A beneficiary identifier is required.')
  return key
}

const makeProfileId = makeRecordId

function emptyState(beneficiaryKey: string | null): BeneficiaryProfileState {
  return {
    documents: isDemoSeedBeneficiary(beneficiaryKey) ? seedDocuments.map((d) => ({ ...d })) : [],
    supportCases: [],
    contactLogs: [],
    queuedMessages: [],
    mergeRequests: [],
    activities: [],
  }
}

function hasOwn<T extends object>(obj: T, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(obj, key)
}

export function isBeneficiaryArchived(beneficiaryId?: string): boolean {
  const id = beneficiaryId?.trim()
  if (!id) return false
  return Boolean(beneficiaryStore.get(id)?.archivedAt)
}

/**
 * Family, education, profile and status records are kept in this browser only. Against a server
 * a write would look saved and then vanish on reload, so it is refused until the server stores
 * them. A write also needs a beneficiary this session knows, and one that is not archived.
 */
export function assertLocalRecordWritable(beneficiaryId: string | undefined, archivedMessage: string): string {
  if (isApiMode) throw new UserFacingError('Changes to this record cannot be saved to the server yet. Nothing was changed.')
  const key = recordKey(beneficiaryId)
  if (!key) throw new UserFacingError('A beneficiary identifier is required.')
  const beneficiary = beneficiaryStore.get(key)
  if (!beneficiary && !isDemoSeedBeneficiary(key)) throw new UserFacingError('This beneficiary record could not be found. Reload the page and try again.')
  if (beneficiary?.archivedAt) throw new UserFacingError(archivedMessage)
  return key
}

/** Contact logs, support cases, outgoing messages and documents exist only in the demo; the server has no place for them. */
export const keepsProfileExtras = !isServerApiMode

/** Authorization context for a beneficiary record: school scope when the school is known, plus grant expiry. */
export const beneficiaryContext = beneficiaryAuthContext

export function useIsBeneficiaryArchived(beneficiaryId?: string): boolean {
  const getSnapshot = useCallback(() => isBeneficiaryArchived(beneficiaryId), [beneficiaryId])
  return useSyncExternalStore(beneficiaryStore.subscribe, getSnapshot, getSnapshot)
}

const readAll = (): StoreMap => storage.read()

const writeAll = (map: StoreMap) => storage.write(map)

function normalizeProfileState(raw: unknown, key: string): BeneficiaryProfileState {
  const fallback = emptyState(key)
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fallback
  const candidate = raw as Partial<BeneficiaryProfileState>
  return {
    documents: Array.isArray(candidate.documents) ? candidate.documents : fallback.documents,
    supportCases: Array.isArray(candidate.supportCases) ? candidate.supportCases : [],
    contactLogs: Array.isArray(candidate.contactLogs) ? candidate.contactLogs : [],
    queuedMessages: Array.isArray(candidate.queuedMessages) ? candidate.queuedMessages : [],
    mergeRequests: Array.isArray(candidate.mergeRequests) ? candidate.mergeRequests : [],
    activities: Array.isArray(candidate.activities) ? candidate.activities : [],
  }
}

function clearBeneficiaryProfileStore() {
  storage.clear()
}

/** Wipes every beneficiary's profile data: a settings reset, limited to system admins and technical operators. */
export function resetBeneficiaryProfileStore() {
  assertAllowed(signedInUser, 'settings.reset', { grantExpiresAt: signedInUser.grantExpiresAt })
  clearBeneficiaryProfileStore()
}

/** Permanently removes one beneficiary's profile data, as part of deleting the archived beneficiary. */
export function purgeBeneficiaryProfile(beneficiaryId: string) {
  assertAllowed(signedInUser, 'beneficiary.delete', beneficiaryContext(beneficiaryId))
  const key = recordKey(beneficiaryId)
  const all = readAll()
  if (!key || !hasOwn(all, key)) return
  delete all[key]
  writeAll(all)
}

registerMockReset('beneficiaryProfile', clearBeneficiaryProfileStore)

function readProfileState(beneficiaryId?: string): BeneficiaryProfileState {
  const key = recordKey(beneficiaryId)
  if (!key) return emptyState(null)
  const all = readAll()
  return hasOwn(all, key) ? normalizeProfileState(all[key], key) : emptyState(key)
}

function isSelfGraduate(beneficiaryId?: string): boolean {
  const own = ownGraduateIdOf(signedInUser.memberId)
  return Boolean(own && own === recordKey(beneficiaryId))
}

/** Staff read a beneficiary's records only when that beneficiary's school is in their scope. */
export function canReadBeneficiaryRecords(beneficiaryId?: string): boolean {
  return canReadBeneficiaryVia(['Beneficiaries'], recordKey(beneficiaryId) ?? '')
}

export function getBeneficiaryProfileState(beneficiaryId?: string): BeneficiaryProfileState {
  if (!canReadBeneficiaryRecords(beneficiaryId)) {
    return {
      documents: [],
      supportCases: [],
      contactLogs: [],
      queuedMessages: [],
      mergeRequests: [],
      activities: [],
    }
  }
  const state = readProfileState(beneficiaryId)
  if (!can(signedInUser, 'beneficiary.supportCase', beneficiaryContext(beneficiaryId))) {
    return { ...state, supportCases: [] }
  }
  // Every reader of the profile state gets the same safeguarding filter, not only the support case list
  return canViewSafeguarding(beneficiaryId) ? state : { ...state, supportCases: state.supportCases.filter((c) => !isSafeguardingCase(c.caseType)) }
}

function mutate(
  beneficiaryId: string | undefined,
  fn: (state: BeneficiaryProfileState) => BeneficiaryProfileState,
): BeneficiaryProfileState {
  const key = assertLocalRecordWritable(beneficiaryId, 'This beneficiary record is archived. Restore it before making changes.')
  const all = readAll()
  const current = hasOwn(all, key) ? normalizeProfileState(all[key], key) : emptyState(key)
  const next = fn(current)
  all[key] = next
  writeAll(all)
  return next
}

export function listBeneficiaryDocuments(beneficiaryId?: string): Doc[] {
  if (!canReadBeneficiaryRecords(beneficiaryId) && !isSelfGraduate(beneficiaryId)) {
    return []
  }
  return readProfileState(beneficiaryId).documents
}

export function addBeneficiaryDocument(beneficiaryId: string | undefined, doc: Omit<Doc, 'id'>): Doc[] {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const name = doc.name.trim()
  if (!name) throw new UserFacingError('Enter a document name.')
  return mutate(beneficiaryId, (s) => ({
    ...s,
    documents: [{ ...doc, name, id: makeProfileId('doc') }, ...s.documents],
  })).documents
}

export function addSelfServiceDocument(graduateId: string, doc: Omit<Doc, 'id'>): Doc[] {
  const targetId = graduateId.trim()
  if (!targetId) throw new UserFacingError('A graduate identifier is required.')
  // Owner only: staff previewing the portal must not write into the graduate's documents
  assertPortalGraduateWrite(targetId, 'portal.transcript.upload')
  return mutate(targetId, (s) => ({
    ...s,
    documents: [{ ...doc, id: makeProfileId('doc') }, ...s.documents],
  })).documents
}

export function replaceBeneficiaryDocument(
  beneficiaryId: string | undefined,
  docId: string,
  replacement: { name?: string; size: string; date: string; uploadedBy: string },
): Doc[] {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  return mutate(beneficiaryId, (s) => ({
    ...s,
    documents: s.documents.map((d) =>
      d.id === docId
        ? {
            ...d,
            name: replacement.name?.trim() ? replacement.name.trim() : d.name,
            size: replacement.size,
            date: replacement.date,
            uploadedBy: replacement.uploadedBy,
          }
        : d,
    ),
  })).documents
}

export function moveBeneficiaryDocument(
  beneficiaryId: string | undefined,
  docId: string,
  category: DocumentCategory,
): Doc[] {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  return mutate(beneficiaryId, (s) => ({
    ...s,
    documents: s.documents.map((d) => (d.id === docId ? { ...d, category } : d)),
  })).documents
}

export function renameBeneficiaryDocument(
  beneficiaryId: string | undefined,
  docId: string,
  nextName: string,
): Doc[] {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const trimmed = nextName.trim()
  if (!trimmed) throw new UserFacingError('Enter a document name.')
  return mutate(beneficiaryId, (s) => ({
    ...s,
    documents: s.documents.map((d) => (d.id === docId ? { ...d, name: trimmed } : d)),
  })).documents
}

export function deleteBeneficiaryDocument(beneficiaryId: string | undefined, docId: string): Doc[] {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  return mutate(beneficiaryId, (s) => ({
    ...s,
    documents: s.documents.filter((d) => d.id !== docId),
  })).documents
}

function isSafeguardingCase(caseType: string): boolean {
  return caseType.toLowerCase().includes('safeguarding')
}

/**
 * Safeguarding cases need a safeguarding grant or the safeguarding focal point role; no role,
 * System Admin included, sees them implicitly.
 */
function canViewSafeguarding(beneficiaryId?: string): boolean {
  return can(signedInUser, 'beneficiary.supportCase', {
    ...(beneficiaryId === undefined ? { grantExpiresAt: signedInUser.grantExpiresAt } : beneficiaryContext(beneficiaryId)),
    sensitivity: 'safeguarding',
    hasSafeguardingGrant: hasSafeguardingGrant(),
  })
}

/** Safeguarding grants come with the server RoleGrant on the signed-in session; the client never assumes one. */
function hasSafeguardingGrant(): boolean {
  return signedInUser.hasSafeguardingGrant === true
}

function openSupportCases(beneficiaryId: string): SupportCaseEntry[] {
  return readProfileState(beneficiaryId).supportCases.filter((c) => c.status === 'Open')
}

/** Open cases the signed-in actor may see; safeguarding cases count only with a safeguarding grant. */
export function openSupportCaseCount(beneficiaryId: string): number {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) return 0
  if (!can(signedInUser, 'beneficiary.supportCase', beneficiaryContext(beneficiaryId))) return 0
  const open = openSupportCases(beneficiaryId)
  return canViewSafeguarding(beneficiaryId) ? open.length : open.filter((c) => !isSafeguardingCase(c.caseType)).length
}

/**
 * True when open cases exist that the actor cannot see. Deletion must still be blocked by them,
 * without disclosing how many there are or what kind.
 */
export function hasHiddenOpenSupportCases(beneficiaryId: string): boolean {
  if (!canReadBeneficiaryRecords(beneficiaryId)) return false
  return openSupportCases(beneficiaryId).length > openSupportCaseCount(beneficiaryId)
}

export function listSupportCases(beneficiaryId?: string): SupportCaseEntry[] {
  if (!can(signedInUser, 'beneficiary.supportCase', beneficiaryContext(beneficiaryId))) return []
  return getBeneficiaryProfileState(beneficiaryId).supportCases
}

export function getActiveSupportCase(beneficiaryId?: string): SupportCaseEntry | null {
  return listSupportCases(beneficiaryId).find((c) => c.status === 'Open') ?? null
}

export function createSupportCase(
  beneficiaryId: string | undefined,
  input: { caseType: string; description: string; createdBy: string },
): SupportCaseEntry {
  const caseType = input.caseType.trim()
  const description = input.description.trim()
  assertAllowed(signedInUser, 'beneficiary.supportCase', {
    ...beneficiaryContext(beneficiaryId),
    ...(isSafeguardingCase(caseType) ? { sensitivity: 'safeguarding' as const, hasSafeguardingGrant: hasSafeguardingGrant() } : {}),
  })
  if (!caseType || !description) throw new UserFacingError('Enter a case type and description.')
  const entry: SupportCaseEntry = {
    id: makeProfileId('case'),
    caseType,
    description,
    createdBy: input.createdBy,
    createdAt: localTodayIso(),
    status: 'Open',
  }
  mutate(beneficiaryId, (s) => ({
    ...s,
    supportCases: [entry, ...s.supportCases],
  }))
  return entry
}

export function listContactLogs(beneficiaryId?: string): ContactLogEntry[] {
  return getBeneficiaryProfileState(beneficiaryId).contactLogs
}

export function addContactLog(
  beneficiaryId: string | undefined,
  input: Omit<ContactLogEntry, 'id'>,
): ContactLogEntry {
  assertAllowed(signedInUser, 'beneficiary.contact', beneficiaryContext(beneficiaryId))
  const outcome = input.outcome.trim()
  const summary = input.summary.trim()
  const date = input.date.trim()
  if (!outcome || !summary || !date) throw new UserFacingError('Enter the date, outcome, and summary for this contact.')
  const entry: ContactLogEntry = { ...input, date, outcome, summary, id: makeProfileId('contact') }
  mutate(beneficiaryId, (s) => ({
    ...s,
    contactLogs: [entry, ...s.contactLogs],
  }))
  return entry
}

export function listQueuedMessages(beneficiaryId?: string): QueuedMessageEntry[] {
  return getBeneficiaryProfileState(beneficiaryId).queuedMessages
}

export function addQueuedMessage(
  beneficiaryId: string | undefined,
  input: Omit<QueuedMessageEntry, 'id' | 'sentAt'>,
): QueuedMessageEntry {
  assertAllowed(signedInUser, 'beneficiary.contact', beneficiaryContext(beneficiaryId))
  const body = input.body.trim()
  const subject = input.subject.trim()
  if (!body) throw new UserFacingError('Enter a message before sending.')
  if (input.channel === 'email' && !subject) throw new UserFacingError('Enter an email subject.')
  const entry: QueuedMessageEntry = {
    ...input,
    subject,
    body,
    id: makeProfileId('msg'),
    sentAt: localTodayIso(),
  }
  mutate(beneficiaryId, (s) => ({
    ...s,
    queuedMessages: [entry, ...s.queuedMessages],
  }))
  return entry
}

export function listMergeRequests(beneficiaryId?: string): MergeRequestEntry[] {
  return getBeneficiaryProfileState(beneficiaryId).mergeRequests
}

export function addMergeRequest(
  beneficiaryId: string | undefined,
  input: Omit<MergeRequestEntry, 'id' | 'requestedAt'>,
): MergeRequestEntry {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const duplicateId = input.duplicateId.trim()
  const reason = input.reason.trim()
  if (!duplicateId || !reason) throw new UserFacingError('Enter the duplicate record ID and reason for merging.')
  if (duplicateId === recordKey(beneficiaryId)) {
    throw new UserFacingError('A beneficiary record cannot be merged with itself.')
  }
  const entry: MergeRequestEntry = {
    ...input,
    duplicateId,
    reason,
    id: makeProfileId('merge'),
    requestedAt: localTodayIso(),
  }
  mutate(beneficiaryId, (s) => ({
    ...s,
    mergeRequests: [entry, ...s.mergeRequests],
  }))
  return entry
}

function visibleBeneficiaryIds(): Set<string> {
  return new Set(
    beneficiaryStore
      .list()
      .filter((b) => canSeeBeneficiaryProfile(b))
      .map((b) => b.id),
  )
}

export function listAllContactLogs(): Array<{ beneficiaryId: string; entry: ContactLogEntry }> {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) return []
  const all = readAll()
  const visible = visibleBeneficiaryIds()
  const out: Array<{ beneficiaryId: string; entry: ContactLogEntry }> = []
  for (const [beneficiaryId, state] of Object.entries(all)) {
    if (!visible.has(beneficiaryId)) continue
    if (!state || typeof state !== 'object' || !Array.isArray(state.contactLogs)) continue
    for (const entry of state.contactLogs) {
      out.push({ beneficiaryId, entry })
    }
  }
  return out
}

export function listProfileActivities(beneficiaryId?: string): ProfileActivityLogEntry[] {
  if (!canReadBeneficiaryRecords(beneficiaryId) && !isSelfGraduate(beneficiaryId)) {
    return []
  }
  return readProfileState(beneficiaryId).activities ?? []
}

export function addProfileActivity(
  beneficiaryId: string | undefined,
  input: Omit<ProfileActivityLogEntry, 'id'>,
): ProfileActivityLogEntry {
  const targetId = requireKey(beneficiaryId)
  const ownGraduateId = ownGraduateIdOf(signedInUser.memberId)
  const isSelfService = Boolean(ownGraduateId && ownGraduateId === targetId)
  if (!isSelfService) {
    // Staff writes need a staff permission on this record; previewing a graduate portal is not one
    const ctx = beneficiaryContext(targetId)
    const staffActions = ['beneficiary.edit', 'beneficiary.note', 'education.record'] as const
    if (!staffActions.some((action) => can(signedInUser, action, ctx))) {
      assertAllowed(signedInUser, 'beneficiary.edit', ctx)
    }
  } else if (!signedInUser.authenticated) {
    throw new UserFacingError('Sign in again to continue.')
  }
  const entry: ProfileActivityLogEntry = { ...input, id: makeProfileId('act') }
  mutate(beneficiaryId, (s) => ({
    ...s,
    activities: [entry, ...(s.activities ?? [])],
  }))
  return entry
}

export interface DashboardActivityFeedItem {
  id: string
  beneficiaryId: string
  beneficiaryName: string
  action: string
  actor: string
  dateIso: string
  when: string
}

export function listAllRecentActivities(): DashboardActivityFeedItem[] {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) return []
  const allowSupportCases = can(signedInUser, 'beneficiary.supportCase')
  const all = readAll()
  const names = new Map(
    beneficiaryStore
      .list()
      .filter((b) => !b.archivedAt && canSeeBeneficiaryProfile(b))
      .map((b) => [b.id, b.name]),
  )
  const formatWhen = (iso: string) => (partsOfIso(iso) ? formatDate(iso) : iso)
  const items: DashboardActivityFeedItem[] = []
  for (const [beneficiaryId, rawState] of Object.entries(all)) {
    const beneficiaryName = names.get(beneficiaryId)
    if (!beneficiaryName) continue
    const state = normalizeProfileState(rawState, beneficiaryId)
    for (const act of state.activities ?? []) {
      items.push({
        id: act.id,
        beneficiaryId,
        beneficiaryName,
        action: act.title,
        actor: act.actor,
        dateIso: act.date,
        when: formatWhen(act.date),
      })
    }
    for (const log of state.contactLogs ?? []) {
      const label = log.kind === 'visit' ? 'School visit' : 'Phone call'
      items.push({
        id: log.id,
        beneficiaryId,
        beneficiaryName,
        action: `${label} logged (${log.outcome})`,
        actor: log.recordedBy,
        dateIso: log.date,
        when: formatWhen(log.date),
      })
    }
    if (allowSupportCases) {
      for (const sc of state.supportCases ?? []) {
        if (isSafeguardingCase(sc.caseType) && !canViewSafeguarding(beneficiaryId)) continue
        items.push({
          id: sc.id,
          beneficiaryId,
          beneficiaryName,
          action: `Opened ${sc.caseType} support case`,
          actor: sc.createdBy,
          dateIso: sc.createdAt,
          when: formatWhen(sc.createdAt),
        })
      }
    }
  }
  return items.sort((a, b) => b.dateIso.localeCompare(a.dateIso))
}

export interface ResolvedBeneficiaryHeader {
  id: string
  name: string
  initials: string
  status: string
  typeBadge: string
  info: { icon: LucideIcon; label: string; value: string }[]
}

/**
 * Resolves the real beneficiary record for sub-pages (family/education forms).
 */
function toBeneficiaryHeader(found: BeneficiarySummary | null): ResolvedBeneficiaryHeader | null {
  if (!found || !canSeeBeneficiaryProfile(found)) return null
  return {
    id: beneficiaryCode(found),
    name: found.name,
    initials: found.initials,
    status: found.status,
    typeBadge: found.stage,
    info: [
      { icon: Home, label: 'School', value: found.school },
      { icon: BookOpen, label: 'Level', value: found.level },
      { icon: MapPin, label: 'County', value: found.county },
      { icon: CalendarDays, label: 'Last Contact', value: lastContactDay(found) },
    ],
  }
}

/** A beneficiary's profile is visible with Beneficiaries access over the school on their record. */
function canSeeBeneficiaryProfile(found: Pick<BeneficiarySummary, 'school'>): boolean {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) return false
  return actorHasOrgScope(signedInUser) || isSchoolInActorScope(signedInUser, found.school)
}

/**
 * Null when no beneficiary has this ID or the actor may not see their profile, so callers can
 * show a not-found state or an ID-only banner.
 */
export function resolveBeneficiaryHeader(beneficiaryId?: string): ResolvedBeneficiaryHeader | null {
  const id = beneficiaryId?.trim()
  return toBeneficiaryHeader(id ? beneficiaryStore.get(id) : null)
}

export function useBeneficiaryHeader(beneficiaryId?: string): ResolvedBeneficiaryHeader | null {
  const getRecord = useCallback(() => {
    const id = beneficiaryId?.trim()
    return id ? beneficiaryStore.get(id) : null
  }, [beneficiaryId])
  const record = useSyncExternalStore(beneficiaryStore.subscribe, getRecord, getRecord)
  const user = useSignedInUser()
  return useMemo(() => {
    void user
    return toBeneficiaryHeader(record)
  }, [record, user])
}
