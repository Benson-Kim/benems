import {
  academicRecords as seedRecords,
  educationDocuments as seedDocuments,
  historyEntries as seedHistory,
  observations as seedObservations,
  teacherComments as seedComments,
} from './educationData'
import type {
  AcademicRecord,
  EducationDocument,
  HistoryEntry,
  Observation,
  TeacherComment,
} from './educationTypes'
import { assertLocalRecordWritable, beneficiaryContext } from './beneficiaryProfileStore'
import { formatDate, localTodayIso } from './dates'
import { UserFacingError } from './errors'
import { useSyncExternalStore } from 'react'
import { registerMockReset } from './mockStore'
import { actorHasOrgScope, assertAllowed, canAccessSection, isSchoolInActorScope } from './permissions'
import { beneficiaryStore } from './beneficiaryList'
import {
  createBeneficiaryMapStorage,
  DEMO_BENEFICIARY_ID,
  isDemoSeedBeneficiary,
  makeRecordId,
  recordKey,
  toSafeMap,
} from './beneficiaryStorage'
import { signedInUser, useSignedInUser } from './session'

interface EducationBucket {
  records: AcademicRecord[]
  observationsByRecord: Record<string, Observation[]>
  documentsByRecord: Record<string, EducationDocument[]>
  commentsByRecord: Record<string, TeacherComment[]>
  historyByRecord: Record<string, HistoryEntry[]>
}

type EducationStoreMap = Record<string, EducationBucket>

const STORAGE_KEY = 'benems.education.v2' // gitleaks:allow
export const SEEDED_EDUCATION_BENEFICIARY_ID = DEMO_BENEFICIARY_ID

function nowStamp() {
  const now = new Date()
  return {
    date: formatDate(localTodayIso()),
    time: now.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' }),
  }
}

export const makeEducationId = makeRecordId

function seedBucket(beneficiaryId?: string): EducationBucket {
  const key = recordKey(beneficiaryId)
  if (!key || !isDemoSeedBeneficiary(key)) {
    return {
      records: [],
      observationsByRecord: {},
      documentsByRecord: {},
      commentsByRecord: {},
      historyByRecord: {},
    }
  }
  const ownerId = key
  const defaultId = seedRecords[0]?.id ?? 'ar-1'
  return {
    records: seedRecords.map((r) => ({ ...r, beneficiaryId: ownerId })),
    observationsByRecord: { [defaultId]: seedObservations.map((o) => ({ ...o })) },
    documentsByRecord: { [defaultId]: seedDocuments.map((d) => ({ ...d })) },
    commentsByRecord: { [defaultId]: seedComments.map((c) => ({ ...c })) },
    historyByRecord: { [defaultId]: seedHistory.map((h) => ({ ...h })) },
  }
}

function hasOwn<T extends object>(obj: T, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(obj, key)
}

let storeVersion = 0
const listeners = new Set<() => void>()

function notifyEducationStore() {
  storeVersion += 1
  for (const listener of [...listeners]) {
    listener()
  }
}

const storage = createBeneficiaryMapStorage<EducationBucket>(STORAGE_KEY, { onSessionClear: notifyEducationStore })

const readAll = (): EducationStoreMap => storage.read()

function handleEducationStorageEvent(event: StorageEvent) {
  if (event.key === null || event.key === STORAGE_KEY) {
    notifyEducationStore()
  }
}

export function subscribeEducationStore(listener: () => void): () => void {
  if (listeners.size === 0 && typeof window !== 'undefined') {
    window.addEventListener('storage', handleEducationStorageEvent)
  }
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0 && typeof window !== 'undefined') {
      window.removeEventListener('storage', handleEducationStorageEvent)
    }
  }
}

const getEducationStoreVersion = () => storeVersion

export function useEducationStoreVersion(): number {
  useSignedInUser()
  return useSyncExternalStore(subscribeEducationStore, getEducationStoreVersion, getEducationStoreVersion)
}

function writeAll(map: EducationStoreMap) {
  storage.write(map)
  notifyEducationStore()
}

function plainRecord<V>(raw: unknown, fallback: Record<string, V>): Record<string, V> {
  return raw && typeof raw === 'object' && !Array.isArray(raw) ? toSafeMap<V>(raw) : fallback
}

function normalizeBucket(raw: unknown, beneficiaryId?: string): EducationBucket {
  const fallback = seedBucket(beneficiaryId)
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fallback
  const candidate = raw as Partial<EducationBucket>
  return {
    records: Array.isArray(candidate.records) ? candidate.records : fallback.records,
    observationsByRecord: plainRecord(candidate.observationsByRecord, fallback.observationsByRecord),
    documentsByRecord: plainRecord(candidate.documentsByRecord, fallback.documentsByRecord),
    commentsByRecord: plainRecord(candidate.commentsByRecord, fallback.commentsByRecord),
    historyByRecord: plainRecord(candidate.historyByRecord, fallback.historyByRecord),
  }
}

function listFromMap<T>(map: Record<string, T[]>, recordId: string): T[] {
  return hasOwn(map, recordId) && Array.isArray(map[recordId]) ? map[recordId] : []
}

function clearEducationStore() {
  storage.clear()
  notifyEducationStore()
}

/** Wipes the whole store: a settings reset, limited to system admins and technical operators. */
export function resetEducationStore() {
  assertAllowed(signedInUser, 'settings.reset', { grantExpiresAt: signedInUser.grantExpiresAt })
  clearEducationStore()
}

/** Permanently removes one beneficiary's data, as part of deleting the archived beneficiary. */
export function purgeEducationBucket(beneficiaryId: string) {
  assertAllowed(signedInUser, 'beneficiary.delete', beneficiaryContext(beneficiaryId))
  const key = recordKey(beneficiaryId)
  const all = readAll()
  if (!key || !hasOwn(all, key)) return
  delete all[key]
  writeAll(all)
}

registerMockReset('education', clearEducationStore)

function readBucket(beneficiaryId?: string): EducationBucket {
  const key = recordKey(beneficiaryId)
  if (!key) return seedBucket(undefined)
  const all = readAll()
  return hasOwn(all, key) ? normalizeBucket(all[key], beneficiaryId) : seedBucket(beneficiaryId)
}

function mutateBucket(
  beneficiaryId: string | undefined,
  fn: (bucket: EducationBucket) => EducationBucket,
): EducationBucket {
  const key = assertLocalRecordWritable(beneficiaryId, 'This beneficiary record is archived. Restore it before changing academic records.')
  const all = readAll()
  const current = hasOwn(all, key) ? normalizeBucket(all[key], key) : seedBucket(key)
  const next = fn(current)
  all[key] = next
  writeAll(all)
  return next
}

function pushHistory(
  bucket: EducationBucket,
  recordId: string,
  entry: Omit<HistoryEntry, 'id' | 'date' | 'time'>,
): Record<string, HistoryEntry[]> {
  const existing = listFromMap(bucket.historyByRecord, recordId)
  const stamp = nowStamp()
  return {
    ...bucket.historyByRecord,
    [recordId]: [
      {
        id: makeEducationId('hist'),
        date: stamp.date,
        time: stamp.time,
        ...entry,
      },
      ...existing,
    ],
  }
}

function canReadEducation(): boolean {
  return canAccessSection(signedInUser, 'Education') || canAccessSection(signedInUser, 'Beneficiaries')
}

export const canReadEducationOf = (beneficiaryId: string): boolean =>
  canReadEducation() && isBeneficiaryInScope(recordKey(beneficiaryId) ?? '')

/** Replaces what is shown for one beneficiary with what the server returned. */
export function showEducation(beneficiaryId: string, records: AcademicRecord[], observationsByRecord: Record<string, Observation[]>): void {
  const key = recordKey(beneficiaryId)
  if (key) writeAll({ ...readAll(), [key]: { ...seedBucket(key), records, observationsByRecord } })
}

export function getStoredEducationBucket(beneficiaryId?: string): EducationBucket | null {
  if (!canReadEducation() || !isBeneficiaryInScope(recordKey(beneficiaryId) ?? '')) return null
  const key = recordKey(beneficiaryId)
  if (!key) return null
  const all = readAll()
  return hasOwn(all, key) ? normalizeBucket(all[key], beneficiaryId) : null
}

export function listAcademicRecords(beneficiaryId?: string): AcademicRecord[] {
  if (!canReadEducation() || !isBeneficiaryInScope(recordKey(beneficiaryId) ?? '')) return []
  return readBucket(beneficiaryId).records
}

/** Records outside the actor's schools are treated as missing unless the actor has organization scope. */
function isBeneficiaryInScope(beneficiaryId: string): boolean {
  if (actorHasOrgScope(signedInUser)) return true
  const school = beneficiaryStore.get(beneficiaryId)?.school
  return Boolean(school) && isSchoolInActorScope(signedInUser, school ?? '')
}

export function findAcademicRecord(
  recordId?: string,
  beneficiaryId?: string,
): { record: AcademicRecord; beneficiaryId: string } | null {
  const normalizedRecordId = recordId?.trim()
  if (!canReadEducation() || !normalizedRecordId) return null
  const found = locateAcademicRecord(normalizedRecordId, recordKey(beneficiaryId))
  return found && isBeneficiaryInScope(found.beneficiaryId) ? found : null
}

function locateAcademicRecord(
  recordId: string,
  beneficiaryKey: string | null,
): { record: AcademicRecord; beneficiaryId: string } | null {
  if (beneficiaryKey) {
    const found = readBucket(beneficiaryKey).records.find((r) => r.id === recordId)
    return found ? { record: found, beneficiaryId: beneficiaryKey } : null
  }
  const all = readAll()
  for (const [key, rawBucket] of Object.entries(all)) {
    const found = normalizeBucket(rawBucket, key).records.find((r) => r.id === recordId)
    if (found) return { record: found, beneficiaryId: key }
  }
  if (isDemoSeedBeneficiary(DEMO_BENEFICIARY_ID)) {
    const seeded = readBucket(DEMO_BENEFICIARY_ID).records.find((r) => r.id === recordId)
    if (seeded) return { record: seeded, beneficiaryId: DEMO_BENEFICIARY_ID }
  }
  return null
}

export function getAcademicRecord(recordId?: string, beneficiaryId?: string): AcademicRecord | undefined {
  return findAcademicRecord(recordId, beneficiaryId)?.record
}

export function addAcademicRecord(record: AcademicRecord, beneficiaryId?: string): AcademicRecord[] {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId ?? record.beneficiaryId))
  if (!record.academicYear.trim() || !record.level.trim() || !record.term.trim()) {
    throw new UserFacingError('Enter the academic year, level, and term.')
  }
  const scoped = beneficiaryId ?? record.beneficiaryId
  return mutateBucket(scoped, (bucket) => {
    const withOwner: AcademicRecord = {
      ...record,
      id: record.id.trim() || makeEducationId('ar'),
      academicYear: record.academicYear.trim(),
      level: record.level.trim(),
      term: record.term.trim(),
      beneficiaryId: scoped,
    }
    const existing = withOwner.isCurrent
      ? bucket.records.map((r) => (r.isCurrent ? { ...r, isCurrent: false } : r))
      : bucket.records
    return {
      ...bucket,
      records: [withOwner, ...existing],
      historyByRecord: pushHistory(bucket, withOwner.id, {
        action: 'Academic Record Created',
        performedBy: withOwner.recordedBy,
        performedByRole: 'Staff',
        details: `${withOwner.level} · ${withOwner.term} · ${withOwner.academicYear}`,
        icon: 'created',
      }),
    }
  }).records
}

export function updateAcademicRecord(
  recordId: string,
  changes: Partial<AcademicRecord>,
  beneficiaryId?: string,
  actorName?: string,
): AcademicRecord | undefined {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const targetOwner = beneficiaryId ?? findAcademicRecord(recordId)?.beneficiaryId
  let updated: AcademicRecord | undefined
  mutateBucket(targetOwner, (bucket) => {
    const records = bucket.records.map((r) => {
      if (r.id !== recordId) return changes.isCurrent && r.isCurrent ? { ...r, isCurrent: false } : r
      updated = { ...r, ...changes, id: r.id }
      return updated
    })
    if (!updated) return bucket
    return {
      ...bucket,
      records,
      historyByRecord: pushHistory(bucket, recordId, {
        action: 'Academic Record Updated',
        performedBy: actorName ?? changes.recordedBy ?? updated.recordedBy ?? 'Staff',
        performedByRole: 'Staff',
        details: `Updated ${updated.level} ${updated.term} (${updated.academicYear}) — Average ${updated.averageGrade}, Position ${updated.position}/${updated.totalInClass}`,
        icon: 'edited',
      }),
    }
  })
  return updated
}

export function deleteAcademicRecord(recordId: string, beneficiaryId?: string): AcademicRecord[] {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const targetOwner = beneficiaryId ?? findAcademicRecord(recordId)?.beneficiaryId
  return mutateBucket(targetOwner, (bucket) => {
    const observationsByRecord = { ...bucket.observationsByRecord }
    const documentsByRecord = { ...bucket.documentsByRecord }
    const commentsByRecord = { ...bucket.commentsByRecord }
    const historyByRecord = { ...bucket.historyByRecord }
    delete observationsByRecord[recordId]
    delete documentsByRecord[recordId]
    delete commentsByRecord[recordId]
    delete historyByRecord[recordId]
    return {
      ...bucket,
      records: bucket.records.filter((r) => r.id !== recordId),
      observationsByRecord,
      documentsByRecord,
      commentsByRecord,
      historyByRecord,
    }
  }).records
}

export function listObservations(recordId: string, beneficiaryId?: string): Observation[] {
  if (!canReadEducation()) return []
  const bucket = readBucket(beneficiaryId)
  return listFromMap(bucket.observationsByRecord, recordId)
}

export function upsertObservation(recordId: string, obs: Observation, beneficiaryId?: string): Observation[] {
  assertAllowed(signedInUser, 'education.record', beneficiaryContext(beneficiaryId))
  if (!obs.title.trim()) throw new UserFacingError('Enter a title for the observation.')
  const targetOwner = beneficiaryId ?? findAcademicRecord(recordId)?.beneficiaryId
  return mutateBucket(targetOwner, (bucket) => {
    const current = listFromMap(bucket.observationsByRecord, recordId)
    const exists = current.some((o) => o.id === obs.id)
    const next = exists ? current.map((o) => (o.id === obs.id ? { ...o, ...obs } : o)) : [obs, ...current]
    return {
      ...bucket,
      observationsByRecord: { ...bucket.observationsByRecord, [recordId]: next },
      historyByRecord: pushHistory(bucket, recordId, {
        action: exists ? 'Observation Updated' : 'Observation Added',
        performedBy: obs.author,
        performedByRole: 'Staff',
        details: obs.title,
        icon: 'observation',
      }),
    }
  }).observationsByRecord[recordId]
}

export function deleteObservation(recordId: string, obsId: string, beneficiaryId?: string): Observation[] {
  assertAllowed(signedInUser, 'education.record', beneficiaryContext(beneficiaryId))
  const targetOwner = beneficiaryId ?? findAcademicRecord(recordId)?.beneficiaryId
  return mutateBucket(targetOwner, (bucket) => {
    const current = listFromMap(bucket.observationsByRecord, recordId)
    const next = current.filter((o) => o.id !== obsId)
    return {
      ...bucket,
      observationsByRecord: { ...bucket.observationsByRecord, [recordId]: next },
    }
  }).observationsByRecord[recordId]
}

export function listEducationDocuments(recordId: string, beneficiaryId?: string): EducationDocument[] {
  if (!canReadEducation()) return []
  const bucket = readBucket(beneficiaryId)
  return listFromMap(bucket.documentsByRecord, recordId)
}

export function addEducationDocument(
  recordId: string,
  doc: EducationDocument,
  beneficiaryId?: string,
): EducationDocument[] {
  assertAllowed(signedInUser, 'education.record', beneficiaryContext(beneficiaryId))
  if (!doc.name.trim()) throw new UserFacingError('Enter a document name.')
  const targetOwner = beneficiaryId ?? findAcademicRecord(recordId)?.beneficiaryId
  return mutateBucket(targetOwner, (bucket) => {
    const current = listFromMap(bucket.documentsByRecord, recordId)
    const next = [doc, ...current]
    return {
      ...bucket,
      documentsByRecord: { ...bucket.documentsByRecord, [recordId]: next },
      historyByRecord: pushHistory(bucket, recordId, {
        action: `${doc.category} Uploaded`,
        performedBy: doc.uploadedBy,
        performedByRole: 'Staff',
        details: doc.description ? `${doc.name} — ${doc.description}` : doc.name,
        icon: 'report-card',
      }),
    }
  }).documentsByRecord[recordId]
}

export function deleteEducationDocument(
  recordId: string,
  docId: string,
  beneficiaryId?: string,
): EducationDocument[] {
  assertAllowed(signedInUser, 'education.record', beneficiaryContext(beneficiaryId))
  const targetOwner = beneficiaryId ?? findAcademicRecord(recordId)?.beneficiaryId
  return mutateBucket(targetOwner, (bucket) => {
    const current = listFromMap(bucket.documentsByRecord, recordId)
    const next = current.filter((d) => d.id !== docId)
    return {
      ...bucket,
      documentsByRecord: { ...bucket.documentsByRecord, [recordId]: next },
    }
  }).documentsByRecord[recordId]
}

export function listTeacherComments(recordId: string, beneficiaryId?: string): TeacherComment[] {
  if (!canReadEducation()) return []
  const bucket = readBucket(beneficiaryId)
  return listFromMap(bucket.commentsByRecord, recordId)
}

export function upsertTeacherComment(
  recordId: string,
  comment: TeacherComment,
  beneficiaryId?: string,
): TeacherComment[] {
  assertAllowed(signedInUser, 'education.record', beneficiaryContext(beneficiaryId))
  if (!comment.comment.trim()) throw new UserFacingError('Enter a teacher comment before saving.')
  const targetOwner = beneficiaryId ?? findAcademicRecord(recordId)?.beneficiaryId
  return mutateBucket(targetOwner, (bucket) => {
    const current = listFromMap(bucket.commentsByRecord, recordId)
    const exists = current.some((c) => c.id === comment.id)
    const next = exists
      ? current.map((c) => (c.id === comment.id ? { ...c, ...comment } : c))
      : [{ ...comment, isLatest: true }, ...current.map((c) => ({ ...c, isLatest: false }))]
    return {
      ...bucket,
      commentsByRecord: { ...bucket.commentsByRecord, [recordId]: next },
      historyByRecord: pushHistory(bucket, recordId, {
        action: exists ? 'Teacher Comment Updated' : 'Teacher Comment Added',
        performedBy: comment.teacherName,
        performedByRole: comment.role,
        details: comment.comment.slice(0, 120),
        icon: 'comment',
      }),
    }
  }).commentsByRecord[recordId]
}

export function deleteTeacherComment(
  recordId: string,
  commentId: string,
  beneficiaryId?: string,
): TeacherComment[] {
  assertAllowed(signedInUser, 'education.record', beneficiaryContext(beneficiaryId))
  const targetOwner = beneficiaryId ?? findAcademicRecord(recordId)?.beneficiaryId
  return mutateBucket(targetOwner, (bucket) => {
    const current = listFromMap(bucket.commentsByRecord, recordId)
    const filtered = current.filter((c) => c.id !== commentId)
    const next =
      filtered.length > 0 && !filtered.some((c) => c.isLatest)
        ? filtered.map((c, idx) => (idx === 0 ? { ...c, isLatest: true } : c))
        : filtered
    return {
      ...bucket,
      commentsByRecord: { ...bucket.commentsByRecord, [recordId]: next },
    }
  }).commentsByRecord[recordId]
}

export function listEducationHistory(recordId: string, beneficiaryId?: string): HistoryEntry[] {
  if (!canReadEducation()) return []
  const bucket = readBucket(beneficiaryId)
  return listFromMap(bucket.historyByRecord, recordId)
}
