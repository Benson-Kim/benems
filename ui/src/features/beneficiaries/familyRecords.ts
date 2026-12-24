import { serverRequest } from '@/lib/apiClient'
import { isServerApiMode } from '@/lib/apiMode'
import { beneficiaryContext, canReadBeneficiaryRecords } from '@/lib/beneficiaryProfileStore'
import { formatDate, isoOfDisplay } from '@/lib/dates'
import {
  deactivateFamilyMember,
  deleteFamilyNote,
  initialsOf,
  reactivateFamilyMember,
  setPrimaryFamilyContact,
  showFamilyState,
  upsertFamilyMember,
  upsertFamilyNote,
} from '@/lib/familyStore'
import type { FamilyMember, FamilyNoteEntry } from '@/lib/familyTypes'
import { assertAllowed } from '@/lib/permissions'
import { beginLoad, explainStale, filled, getAll, localDay, seg } from '@/lib/serverRecords'
import { signedInUser } from '@/lib/session'

/** Family saves for the screens: kept in this browser in the demo, sent to the server otherwise. */

interface MemberRow {
  id: string
  version: number
  full_name: string
  relationship: string
  is_primary_contact: boolean
  phone: string
  email: string
  occupation: string
  date_of_birth: string | null
  gender: string
  marital_status: string
  employment_status: string
  education_level: string
  monthly_income: string
  id_number: string
  notes: string
  archived_at: string | null
  archive_reason: string
  created_at: string
}

type NoteAudience = 'school_staff' | 'all_staff' | 'private'

interface NoteRow {
  id: string
  version: number
  member_id: string | null
  body: string
  audience: NoteAudience
  noted_on: string
  author_id: string
  author_name: string
}

const audiences: Readonly<Record<string, NoteAudience>> = {
  'Visible to School Staff': 'school_staff',
  'Visible to All Staff': 'all_staff',
  'Private (Admin Only)': 'private',
}
const visibilityOf = (audience: NoteAudience) => Object.keys(audiences).find((label) => audiences[label] === audience)

const contactLabel = (m: Pick<FamilyMember, 'name' | 'relationship'>) => `${m.name} (${m.relationship})`

function ageOn(birthday: string, today = new Date()): number | undefined {
  const [y, m, d] = birthday.split('-').map(Number)
  const hadBirthday = today.getMonth() + 1 > m || (today.getMonth() + 1 === m && today.getDate() >= d)
  const age = today.getFullYear() - y - (hadBirthday ? 0 : 1)
  return age >= 0 && age <= 120 ? age : undefined
}

const toMember = (row: MemberRow): FamilyMember => ({
  id: row.id,
  version: row.version,
  name: row.full_name,
  initials: initialsOf(row.full_name),
  relationship: row.relationship,
  phone: filled(row.phone),
  email: filled(row.email),
  occupation: filled(row.occupation),
  dob: row.date_of_birth ? formatDate(row.date_of_birth) : undefined,
  age: row.date_of_birth ? ageOn(row.date_of_birth) : undefined,
  gender: filled(row.gender),
  maritalStatus: filled(row.marital_status),
  employmentStatus: filled(row.employment_status),
  educationLevel: filled(row.education_level),
  monthlyIncome: filled(row.monthly_income),
  idNumber: filled(row.id_number),
  notes: filled(row.notes),
  dateAdded: formatDate(localDay(row.created_at)),
  status: row.archived_at ? 'Inactive' : 'Active',
  deactivationReason: filled(row.archive_reason),
})

const toNote = (row: NoteRow): FamilyNoteEntry => ({
  id: row.id,
  version: row.version,
  text: row.body,
  author: row.author_name,
  authorId: row.author_id,
  timestamp: formatDate(row.noted_on),
  date: row.noted_on,
  visibility: visibilityOf(row.audience),
})

const root = (beneficiaryId: string) => `/beneficiaries/${seg(beneficiaryId)}`

/** Reads one beneficiary's family from the server into the store the family screens show. */
export async function loadFamily(beneficiaryId: string, signal?: AbortSignal): Promise<void> {
  if (!isServerApiMode || !canReadBeneficiaryRecords(beneficiaryId)) return
  const path = `${root(beneficiaryId)}/family`
  const isNewest = beginLoad(path)
  const [active, inactive, notes] = await Promise.all([
    getAll<MemberRow>(path, {}, signal),
    getAll<MemberRow>(path, { archived: true }, signal),
    getAll<NoteRow>(`${root(beneficiaryId)}/notes`, {}, signal),
  ])
  if (!isNewest()) return
  const primary = active.find((m) => m.is_primary_contact)
  showFamilyState(beneficiaryId, {
    members: [...active, ...inactive].map(toMember),
    notes: notes.map(toNote),
    documents: [],
    primaryContact: primary ? contactLabel(toMember(primary)) : 'None assigned',
  })
}

/** Sends one change and shows the result; the reload also brings in what others changed meanwhile. */
async function change(beneficiaryId: string, action: 'beneficiary.edit' | 'beneficiary.note', send: () => Promise<unknown>): Promise<void> {
  assertAllowed(signedInUser, action, beneficiaryContext(beneficiaryId))
  await explainStale(send, () => loadFamily(beneficiaryId))
}

const memberBody = (member: FamilyMember) => ({
  full_name: member.name,
  relationship: member.relationship,
  phone: member.phone ?? '',
  email: member.email ?? '',
  occupation: member.occupation ?? '',
  date_of_birth: isoOfDisplay(member.dob ?? '') || null,
  gender: member.gender ?? '',
  marital_status: member.maritalStatus ?? '',
  employment_status: member.employmentStatus ?? '',
  education_level: member.educationLevel ?? '',
  monthly_income: member.monthlyIncome ?? '',
  id_number: member.idNumber ?? '',
  notes: member.notes ?? '',
})

/** `original` is the member as the form opened it, or null for a new one. Only what differs from it is sent. */
export async function saveFamilyMember(
  beneficiaryId: string,
  member: FamilyMember,
  original: FamilyMember | null,
  idempotencyKey?: string,
): Promise<void> {
  if (!isServerApiMode) {
    upsertFamilyMember(beneficiaryId, member)
    return
  }
  const path = `${root(beneficiaryId)}/family`
  const body = memberBody(member)
  if (!original) {
    await change(beneficiaryId, 'beneficiary.edit', () => serverRequest(path, { method: 'POST', body, idempotencyKey }))
    return
  }
  const before: Record<string, unknown> = memberBody(original)
  const changed = Object.fromEntries(Object.entries(body).filter(([field, value]) => value !== before[field]))
  if (Object.keys(changed).length === 0) return
  await change(beneficiaryId, 'beneficiary.edit', () =>
    serverRequest(`${path}/${seg(original.id)}`, { method: 'PATCH', version: original.version, body: changed, idempotencyKey }),
  )
}

const memberCommand = (beneficiaryId: string, member: FamilyMember, command: string, body: object, idempotencyKey?: string) =>
  change(beneficiaryId, 'beneficiary.edit', () =>
    serverRequest(`${root(beneficiaryId)}/family/${seg(member.id)}/${command}`, { method: 'POST', version: member.version, body, idempotencyKey }),
  )

export async function deactivateMember(
  beneficiaryId: string,
  member: FamilyMember,
  reason: string,
  notes?: string,
  idempotencyKey?: string,
): Promise<void> {
  if (!isServerApiMode) {
    deactivateFamilyMember(beneficiaryId, member.id, reason, notes)
    return
  }
  await memberCommand(beneficiaryId, member, 'archive', { reason: notes?.trim() ? `${reason}: ${notes.trim()}` : reason }, idempotencyKey)
}

export async function reactivateMember(beneficiaryId: string, member: FamilyMember, idempotencyKey?: string): Promise<void> {
  if (!isServerApiMode) reactivateFamilyMember(beneficiaryId, member.id)
  else await memberCommand(beneficiaryId, member, 'restore', {}, idempotencyKey)
}

export async function choosePrimaryContact(beneficiaryId: string, member: FamilyMember, idempotencyKey?: string): Promise<void> {
  if (!isServerApiMode) setPrimaryFamilyContact(beneficiaryId, contactLabel(member))
  else await memberCommand(beneficiaryId, member, 'primary-contact', {}, idempotencyKey)
}

export async function saveFamilyNote(beneficiaryId: string, note: FamilyNoteEntry, idempotencyKey?: string): Promise<void> {
  if (!isServerApiMode) {
    upsertFamilyNote(beneficiaryId, note)
    return
  }
  // An unknown choice falls to the narrowest audience, never a wider one than the writer picked
  const audience = audiences[note.visibility ?? ''] ?? 'private'
  const body = { body: note.text, audience, noted_on: note.date ?? null, member_id: note.memberId ?? null }
  await change(beneficiaryId, 'beneficiary.note', () => serverRequest(`${root(beneficiaryId)}/notes`, { method: 'POST', body, idempotencyKey }))
}

/** The demo deletes a note; the server archives it and keeps the reason. */
export async function removeFamilyNote(beneficiaryId: string, note: FamilyNoteEntry, reason: string, idempotencyKey?: string): Promise<void> {
  if (!isServerApiMode) {
    deleteFamilyNote(beneficiaryId, note.id)
    return
  }
  await change(beneficiaryId, 'beneficiary.note', () =>
    serverRequest(`${root(beneficiaryId)}/notes/${seg(note.id)}/archive`, { method: 'POST', version: note.version, body: { reason }, idempotencyKey }),
  )
}
