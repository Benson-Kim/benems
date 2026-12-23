import { UserFacingError } from './errors'
import { asOfDate } from './engagement'
import type { CsvTable, CsvValue } from './csv'
import type { DownloadDoc } from './download'
import { beneficiaryStore } from './beneficiaryList'
import { currentEnrolments, graduateRows } from './graduates'
import { fetchPublicProjection } from './publicProjection'
import { registerMockReset } from './mockStore'
import { assertAllowed, can } from './permissions'
import { signedInUser, subscribeSession } from './session'

export const reauthWindowMinutes = 5
export const snapshotLifetimeHours = 24
export const minPurposeLength = 10

const minute = 60_000
const anchor = Date.parse(`${asOfDate}T09:00:00Z`)
const started = Date.now()
export const exportClock = () => anchor + (Date.now() - started)

export interface ExportKind {
  id: string
  label: string
  rowScope: string
  columns: readonly string[]
  withheld: readonly string[]
}

interface ExportSource extends ExportKind {
  rows: () => Promise<CsvValue[][]>
}

const graduateList: ExportSource = {
  id: 'graduate-list',
  label: 'Graduate list',
  rowScope: 'Graduates with a KH code, archived records excluded',
  columns: ['KH code', 'Name', 'KCSE year', 'Status', 'Current courses'],
  withheld: ['National ID', 'Bank details', 'Full date of birth', 'Follow-up reasons', 'Scholarship narratives'],
  rows: async () => {
    await beneficiaryStore.refresh()
    return graduateRows()
      .filter((g) => g.status !== 'Archived')
      .map((g) => [g.id, g.name, g.kcseYear ?? '', g.status, currentEnrolments(g).length])
  },
}

const publicCounts: ExportSource = {
  id: 'public-counts',
  label: 'Public projection counts',
  rowScope: 'The public projection tables, with cells below 5 left blank',
  columns: ['Table', 'Group', 'Graduates'],
  withheld: ['Counts below 5', 'Names and KH codes'],
  rows: async () => (await fetchPublicProjection()).tables.flatMap((t) => t.cells.map((c) => [t.title, c.label, c.value])),
}

const sources: readonly ExportSource[] = [graduateList, publicCounts]

export const exportKinds: readonly ExportKind[] = sources.map(({ id, label, rowScope, columns, withheld }) => ({
  id,
  label,
  rowScope,
  columns,
  withheld,
}))

export type ExportState = 'Ready' | 'Expired'

export const exportStateStyles: Record<ExportState, string> = {
  Ready: 'bg-success/10 text-success',
  Expired: 'bg-surface-muted text-ink-soft',
}

export interface ExportTicket {
  id: string
  kind: string
  purpose: string
  requester: string
  columns: readonly string[]
  snapshotAt: string
  expiresAt: string
  downloads: number
  state: ExportState
}

interface Snapshot extends Omit<ExportTicket, 'state'> {
  kindId: string
  requesterId: string
  payload: CsvTable | null
  loadPayload: () => Promise<CsvTable>
}

export interface ExportAccess {
  user: string
  role: string
  canExport: boolean
  lastSignIn: string
  reauthValidUntil: string | null
}

const sessionState = { lastSignIn: anchor - 90 * minute }
const currentActor = () => ({
  memberId: signedInUser.memberId,
  user: signedInUser.name,
  role: signedInUser.role,
  canExport: can(signedInUser, 'export.request'),
})

let sequence = 0

function snap(source: ExportSource, purpose: string, at: number, preloaded: CsvTable | null = null): Snapshot {
  sequence += 1
  return {
    id: `EXP-${String(sequence).padStart(4, '0')}`,
    kindId: source.id,
    kind: source.label,
    purpose,
    requester: signedInUser.name,
    requesterId: signedInUser.memberId,
    columns: source.columns,
    snapshotAt: new Date(at).toISOString(),
    expiresAt: new Date(at + snapshotLifetimeHours * 60 * minute).toISOString(),
    downloads: 0,
    payload: preloaded,
    loadPayload: async () => ({ header: source.columns, rows: await source.rows() }),
  }
}

function seedSnapshots(): Snapshot[] {
  sequence = 0
  return [
    { ...snap(graduateList, 'Annual board review of graduate status', anchor - 25 * 60 * minute), downloads: 1 },
    snap(publicCounts, 'Draft figures for the impact slides, before G08 approval', anchor - 75 * minute),
  ]
}

let snapshots: Snapshot[] | null = null

function ensureSnapshots(): Snapshot[] {
  if (!snapshots) snapshots = seedSnapshots()
  return snapshots
}

function clearExports() {
  sessionState.lastSignIn = anchor - 90 * minute
  snapshots = null
}

/** Clears every export snapshot; a settings reset, so only a system admin or technical operator may do it. */
export function resetExports() {
  assertAllowed(signedInUser, 'settings.reset', { grantExpiresAt: signedInUser.grantExpiresAt })
  clearExports()
}

/** Test helper: clears snapshots without an actor, so suites can start clean under any role. */
export const resetExportsForTests = clearExports

registerMockReset('exports', clearExports)
subscribeSession(() => {
  sessionState.lastSignIn = anchor - 90 * minute
  snapshots = null
})

const stateOf = (s: Snapshot, now: number): ExportState => (now >= Date.parse(s.expiresAt) ? 'Expired' : 'Ready')

const ticket = (s: Snapshot, now: number): ExportTicket => ({
  id: s.id,
  kind: s.kind,
  purpose: s.purpose,
  requester: s.requester,
  columns: s.columns,
  snapshotAt: s.snapshotAt,
  expiresAt: s.expiresAt,
  downloads: s.downloads,
  state: stateOf(s, now),
})

const reauthUntil = () => sessionState.lastSignIn + reauthWindowMinutes * minute

export async function fetchExportAccess(now = exportClock()): Promise<ExportAccess> {
  const { user, role, canExport } = currentActor()
  const { lastSignIn } = sessionState
  return {
    user,
    role,
    canExport,
    lastSignIn: new Date(lastSignIn).toISOString(),
    reauthValidUntil: now >= lastSignIn && now <= reauthUntil() ? new Date(reauthUntil()).toISOString() : null,
  }
}

export async function signInAgain(now = exportClock()) {
  assertAllowed(signedInUser, 'export.request', { grantExpiresAt: signedInUser.grantExpiresAt })
  sessionState.lastSignIn = now
}

export async function fetchExports(now = exportClock()): Promise<ExportTicket[]> {
  const { memberId, canExport } = currentActor()
  if (!canExport) return []
  return ensureSnapshots()
    .filter((s) => s.requesterId === memberId)
    .sort((a, b) => b.snapshotAt.localeCompare(a.snapshotAt))
    .map((s) => ticket(s, now))
}

const exportContext = () => ({ grantExpiresAt: signedInUser.grantExpiresAt })

export async function requestExport(input: { kindId: string; purpose: string }, now = exportClock()): Promise<ExportTicket> {
  assertAllowed(signedInUser, 'export.request', exportContext())
  const source = sources.find((k) => k.id === input.kindId)
  if (!source) throw new UserFacingError('Choose a report to export.')
  const purpose = input.purpose.trim()
  if (purpose.length < minPurposeLength) throw new UserFacingError(`State the purpose in at least ${minPurposeLength} characters.`)
  if (now < sessionState.lastSignIn || now > reauthUntil()) {
    throw new UserFacingError(`Sign in again first: exports need a sign-in within the last ${reauthWindowMinutes} minutes.`)
  }
  const preloaded: CsvTable = { header: source.columns, rows: await source.rows() }
  assertAllowed(signedInUser, 'export.request', exportContext())
  const snapshot = snap(source, purpose, now, preloaded)
  ensureSnapshots().push(snapshot)
  return ticket(snapshot, now)
}

export async function downloadExport(id: string, now = exportClock()): Promise<DownloadDoc> {
  assertAllowed(signedInUser, 'export.request', exportContext())
  const { memberId, canExport } = currentActor()
  const snapshot = ensureSnapshots().find((s) => s.id === id)
  if (!snapshot || !canExport || snapshot.requesterId !== memberId) throw new UserFacingError('This export is not available.')
  if (stateOf(snapshot, now) === 'Expired') throw new UserFacingError('This snapshot has expired. Request a new export.')
  const source = sources.find((k) => k.id === snapshot.kindId)
  if (!source || source.columns.join('|') !== snapshot.columns.join('|')) {
    throw new UserFacingError('The permitted columns changed since this snapshot. Request a new export.')
  }
  const table = snapshot.payload ?? (await snapshot.loadPayload())
  snapshot.payload = table
  snapshot.downloads += 1
  return {
    title: snapshot.kind,
    subtitle: `Export ${snapshot.id} · snapshot ${snapshot.snapshotAt.slice(0, 16).replace('T', ' ')} · ${snapshot.purpose}`,
    fileBase: `${snapshot.kindId}-${snapshot.id}`,
    table: { header: [...table.header], rows: table.rows.map((row) => [...row]) },
  }
}
