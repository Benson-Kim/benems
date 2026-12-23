import { beneficiaryStore } from './beneficiaryList'
import { beneficiaryContext, isBeneficiaryArchived } from './beneficiaryProfileStore'
import { UserFacingError } from './errors'
import {
  beneficiary as seededBeneficiary,
  currentPrimaryContact as seedPrimaryContact,
  familyDocuments as seedDocuments,
  familyMembers as seedMembers,
  familyNotes as seedNotes,
  familyOverview as seedOverview,
} from './familyData'
import type { FamilyDocumentEntry, FamilyMember, FamilyNoteEntry, FamilyOverview } from './familyTypes'
import { useCallback, useMemo, useSyncExternalStore } from 'react'
import { registerMockReset } from './mockStore'
import { assertAllowed, canAccessSection } from './permissions'
import { signedInUser, useSignedInUser } from './session'

export interface FamilyRecordState {
  members: FamilyMember[]
  notes: FamilyNoteEntry[]
  documents: FamilyDocumentEntry[]
  primaryContact: string
}

const STORAGE_KEY = 'benems.family.v1' // gitleaks:allow
const DEFAULT_BENEFICIARY_ID = 'default'

type FamilyStoreMap = Record<string, FamilyRecordState>

function isSeededBeneficiary(key: string): boolean {
  return key === DEFAULT_BENEFICIARY_ID || key === seededBeneficiary.id
}

function cloneSeed(key: string): FamilyRecordState {
  if (!isSeededBeneficiary(key)) {
    return {
      members: [],
      notes: [],
      documents: [],
      primaryContact: 'None assigned',
    }
  }
  return {
    members: seedMembers.map((m) => ({ ...m, status: m.status ?? 'Active' })),
    notes: seedNotes.map((n) => ({ ...n })),
    documents: seedDocuments.map((d) => ({ ...d })),
    primaryContact: seedPrimaryContact,
  }
}

export function getFamilyOverview(beneficiaryId?: string): FamilyOverview {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) {
    return {
      familyStatus: 'Not recorded',
      householdSize: '0 active members',
      residence: 'Not recorded',
      socioeconomicStatus: 'Not recorded',
      primaryLanguage: 'Not recorded',
      housingType: 'Not recorded',
      accessToBasicServices: 'Not recorded',
      distanceToSchool: 'Not recorded',
    }
  }
  const key = keyFor(beneficiaryId)
  const activeCount = getFamilyState(beneficiaryId).members.filter((m) => m.status !== 'Inactive').length
  const householdSize = `${activeCount} active member${activeCount === 1 ? '' : 's'}`
  if (isSeededBeneficiary(key)) {
    return { ...seedOverview, householdSize }
  }
  const beneficiary = beneficiaryId?.trim() ? beneficiaryStore.get(beneficiaryId.trim()) : null
  return {
    familyStatus: activeCount > 0 ? 'Recorded' : 'Not recorded',
    householdSize,
    residence: beneficiary?.county ? `${beneficiary.county} County` : 'Not recorded',
    socioeconomicStatus: 'Not recorded',
    primaryLanguage: 'Not recorded',
    housingType: 'Not recorded',
    accessToBasicServices: 'Not recorded',
    distanceToSchool: 'Not recorded',
  }
}

function hasOwn<T extends object>(obj: T, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(obj, key)
}

function readAll(): FamilyStoreMap {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return {}
    const parsed: unknown = JSON.parse(raw)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? (parsed as FamilyStoreMap) : {}
  } catch {
    return {}
  }
}

let storeVersion = 0
const listeners = new Set<() => void>()

function notifyFamilyStore() {
  storeVersion += 1
  for (const listener of [...listeners]) {
    listener()
  }
}

function handleFamilyStorageEvent(event: StorageEvent) {
  if (event.key === null || event.key === STORAGE_KEY) {
    notifyFamilyStore()
  }
}

export function subscribeFamilyStore(listener: () => void): () => void {
  if (listeners.size === 0 && typeof window !== 'undefined') {
    window.addEventListener('storage', handleFamilyStorageEvent)
  }
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0 && typeof window !== 'undefined') {
      window.removeEventListener('storage', handleFamilyStorageEvent)
    }
  }
}

const getFamilyStoreVersion = () => storeVersion

export function useFamilyStoreVersion(): number {
  useSignedInUser()
  return useSyncExternalStore(subscribeFamilyStore, getFamilyStoreVersion, getFamilyStoreVersion)
}

export function useFamilyOverview(beneficiaryId?: string): FamilyOverview {
  const version = useFamilyStoreVersion()
  const user = useSignedInUser()
  const getBeneficiary = useCallback(() => {
    const id = beneficiaryId?.trim()
    return id ? beneficiaryStore.get(id) : null
  }, [beneficiaryId])
  const beneficiary = useSyncExternalStore(beneficiaryStore.subscribe, getBeneficiary, getBeneficiary)
  return useMemo(() => {
    void version
    void user
    void beneficiary
    return getFamilyOverview(beneficiaryId)
  }, [beneficiaryId, version, user, beneficiary])
}

function writeAll(map: FamilyStoreMap) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(map))
  } catch {
    // Ignore storage quota / private mode errors.
  }
  notifyFamilyStore()
}

function normalizeFamilyState(raw: unknown, key: string): FamilyRecordState {
  const fallback = cloneSeed(key)
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fallback
  const candidate = raw as Partial<FamilyRecordState>
  return {
    members: Array.isArray(candidate.members) ? candidate.members : fallback.members,
    notes: Array.isArray(candidate.notes) ? candidate.notes : fallback.notes,
    documents: Array.isArray(candidate.documents) ? candidate.documents : fallback.documents,
    primaryContact: typeof candidate.primaryContact === 'string' ? candidate.primaryContact : fallback.primaryContact,
  }
}

function clearFamilyStore() {
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // Ignore storage access errors.
  }
  notifyFamilyStore()
}

/** Wipes the whole store: a settings reset, limited to system admins and technical operators. */
export function resetFamilyStore() {
  assertAllowed(signedInUser, 'settings.reset', { grantExpiresAt: signedInUser.grantExpiresAt })
  clearFamilyStore()
}

/** Permanently removes one beneficiary's data, as part of deleting the archived beneficiary. */
export function purgeFamilyState(beneficiaryId: string) {
  assertAllowed(signedInUser, 'beneficiary.delete', beneficiaryContext(beneficiaryId))
  const key = keyFor(beneficiaryId)
  const all = readAll()
  if (!hasOwn(all, key)) return
  delete all[key]
  writeAll(all)
}

registerMockReset('family', clearFamilyStore)

function keyFor(beneficiaryId?: string): string {
  return beneficiaryId && beneficiaryId.trim() ? beneficiaryId.trim() : DEFAULT_BENEFICIARY_ID
}

export function getFamilyState(beneficiaryId?: string): FamilyRecordState {
  if (!canAccessSection(signedInUser, 'Beneficiaries')) {
    return { members: [], notes: [], documents: [], primaryContact: '' }
  }
  const key = keyFor(beneficiaryId)
  const all = readAll()
  return hasOwn(all, key) ? normalizeFamilyState(all[key], key) : cloneSeed(key)
}

function mutate(beneficiaryId: string | undefined, fn: (state: FamilyRecordState) => FamilyRecordState): FamilyRecordState {
  if (isBeneficiaryArchived(beneficiaryId)) {
    throw new UserFacingError('This beneficiary record is archived. Restore it before changing family records.')
  }
  const key = keyFor(beneficiaryId)
  const all = readAll()
  const current = hasOwn(all, key) ? normalizeFamilyState(all[key], key) : cloneSeed(key)
  const next = fn(current)
  all[key] = next
  writeAll(all)
  return next
}

export function makeId(prefix: string): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID().slice(0, 8)}`
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`
}

export function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  if (parts.length === 0) return 'FM'
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase()
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase()
}

export function upsertFamilyMember(beneficiaryId: string | undefined, member: FamilyMember): FamilyRecordState {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const name = member.name.trim()
  const relationship = member.relationship.trim()
  if (!name || !relationship) throw new UserFacingError('Enter the family member name and relationship.')
  const id = member.id.trim() || makeId('fm')
  return mutate(beneficiaryId, (state) => {
    const exists = state.members.some((m) => m.id === id)
    const normalized: FamilyMember = { status: 'Active', ...member, id, name, relationship }
    const members = exists
      ? state.members.map((m) => (m.id === member.id ? { ...m, ...normalized } : m))
      : [normalized, ...state.members]
    return { ...state, members }
  })
}

export function deactivateFamilyMember(
  beneficiaryId: string | undefined,
  memberId: string,
  reason: string,
  notes?: string,
): FamilyRecordState {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const trimmedReason = reason.trim()
  if (!trimmedReason) throw new UserFacingError('Give a reason for deactivating this family member.')
  return mutate(beneficiaryId, (state) => {
    const target = state.members.find((m) => m.id === memberId)
    if (!target) throw new UserFacingError('This family member no longer exists.')
    if (target.status === 'Inactive') throw new UserFacingError('This family member is already inactive.')
    const targetLabel = `${target.name} (${target.relationship})`
    const primaryContact =
      target && (state.primaryContact === targetLabel || state.primaryContact === target.name)
        ? 'None assigned'
        : state.primaryContact
    return {
      ...state,
      primaryContact,
      members: state.members.map((m) =>
        m.id === memberId
          ? {
              ...m,
              status: 'Inactive' as const,
              deactivationReason: trimmedReason,
              deactivationNotes: notes?.trim() || undefined,
            }
          : m,
      ),
    }
  })
}

export function reactivateFamilyMember(beneficiaryId: string | undefined, memberId: string): FamilyRecordState {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  return mutate(beneficiaryId, (state) => {
    const target = state.members.find((m) => m.id === memberId)
    if (!target) throw new UserFacingError('This family member no longer exists.')
    if (target.status !== 'Inactive') throw new UserFacingError('This family member is already active.')
    return {
      ...state,
      members: state.members.map((m) =>
        m.id === memberId
          ? {
              ...m,
              status: 'Active' as const,
              deactivationReason: undefined,
              deactivationNotes: undefined,
            }
          : m,
      ),
    }
  })
}

export function removeFamilyMember(beneficiaryId: string | undefined, memberId: string): FamilyRecordState {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  return mutate(beneficiaryId, (state) => {
    const target = state.members.find((m) => m.id === memberId)
    const targetLabel = target ? `${target.name} (${target.relationship})` : null
    const primaryContact =
      target && (state.primaryContact === targetLabel || state.primaryContact === target.name)
        ? 'None assigned'
        : state.primaryContact
    return {
      ...state,
      primaryContact,
      members: state.members.filter((m) => m.id !== memberId),
    }
  })
}

export function setPrimaryFamilyContact(beneficiaryId: string | undefined, contactLabel: string): FamilyRecordState {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const label = contactLabel.trim()
  if (!label) throw new UserFacingError('Select a primary contact.')
  return mutate(beneficiaryId, (state) => {
    const matched = state.members.find((m) => `${m.name} (${m.relationship})` === label || m.name === label)
    if (matched?.status === 'Inactive') {
      throw new UserFacingError('An inactive family member cannot be set as the primary contact.')
    }
    return {
      ...state,
      primaryContact: label,
    }
  })
}

export function upsertFamilyNote(beneficiaryId: string | undefined, note: FamilyNoteEntry): FamilyRecordState {
  assertAllowed(signedInUser, 'beneficiary.note', beneficiaryContext(beneficiaryId))
  const text = note.text.trim()
  if (!text) throw new UserFacingError('Enter a note before saving.')
  const normalized: FamilyNoteEntry = { ...note, id: note.id.trim() || makeId('fn'), text }
  return mutate(beneficiaryId, (state) => {
    const exists = state.notes.some((n) => n.id === normalized.id)
    const notes = exists
      ? state.notes.map((n) => (n.id === normalized.id ? { ...n, ...normalized } : n))
      : [normalized, ...state.notes]
    return { ...state, notes }
  })
}

export function deleteFamilyNote(beneficiaryId: string | undefined, noteId: string): FamilyRecordState {
  assertAllowed(signedInUser, 'beneficiary.note', beneficiaryContext(beneficiaryId))
  return mutate(beneficiaryId, (state) => ({
    ...state,
    notes: state.notes.filter((n) => n.id !== noteId),
  }))
}

export function addFamilyDocument(beneficiaryId: string | undefined, doc: FamilyDocumentEntry): FamilyRecordState {
  assertAllowed(signedInUser, 'beneficiary.edit', beneficiaryContext(beneficiaryId))
  const name = doc.name.trim()
  if (!name) throw new UserFacingError('Enter a document name.')
  const normalized: FamilyDocumentEntry = { ...doc, id: doc.id.trim() || makeId('fd'), name }
  return mutate(beneficiaryId, (state) => ({
    ...state,
    documents: [normalized, ...state.documents],
  }))
}
