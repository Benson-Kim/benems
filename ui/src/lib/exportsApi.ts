import { apiBaseUrl, fileFetch, recordFetch } from './apiClient'
import { asRecord, failure, HIDDEN_CHARACTERS, isOk, items, json, str, text } from './authHttp'
import { downloadFormats, type DownloadFormat } from './download'
import { UserFacingError } from './errors'
import { triggerDownload } from './fileSave'
import { assertAllowed, type Action } from './permissions'
import { signedInUser } from './session'

export const EXPORT_PAGE_SIZE = 25
export const MIN_PURPOSE = 10
export const MIN_NOTE = 3
export const MAX_TEXT = 1000

const SENSITIVITIES = ['none', 'personal', 'sensitive', 'safeguarding'] as const
export type Sensitivity = (typeof SENSITIVITIES)[number]

export interface ExportColumn {
  key: string
  label: string
  sensitivity: Sensitivity
}

export interface ExportDataset {
  key: string
  label: string
  rowScope: string
  columns: ExportColumn[]
  withheld: string[]
}

export const EXPORT_STATUSES = ['awaiting_approval', 'queued', 'processing', 'ready', 'declined', 'failed', 'expired'] as const
export type ExportStatus = (typeof EXPORT_STATUSES)[number]

export interface ServerExport {
  id: string
  requestedById: string
  dataset: string
  datasetLabel: string
  columns: string[]
  format: DownloadFormat
  purpose: string
  sensitivity: Sensitivity
  rowCount: number
  approvalRequired: boolean
  status: ExportStatus
  decisionNote: string
  createdAt: string
  expiresAt: string
  downloadCount: number
}

export interface CursorPage<T> {
  rows: T[]
  nextCursor: string | null
}

export interface ExportInput {
  dataset: ExportDataset
  format: DownloadFormat
  purpose: string
  /** Sensitive columns picked by hand; every other column is always included. */
  sensitiveColumns: readonly string[]
}

/** Columns left out unless someone picks them, because asking for one always needs a second person. */
export const isSensitive = (column: Pick<ExportColumn, 'sensitivity'>) => column.sensitivity === 'sensitive' || column.sensitivity === 'safeguarding'

const unreadable = () => new UserFacingError('The server returned an export this app cannot read.')
const oneOf = <T extends string>(value: unknown, known: readonly T[]): T => {
  const found = known.find((k) => k === value)
  if (!found) throw unreadable()
  return found
}
const required = (value: unknown): string => {
  const found = str(value)
  if (!found) throw unreadable()
  return found
}
const count = (value: unknown): number => (typeof value === 'number' && Number.isFinite(value) ? value : 0)
const strings = (value: unknown): string[] => (Array.isArray(value) ? value.filter((v) => typeof v === 'string') : [])
const FORMATS = Object.keys(downloadFormats) as DownloadFormat[]

function toDataset(raw: unknown): ExportDataset {
  const r = asRecord(raw)
  return {
    key: required(r.key),
    label: text(r.label),
    rowScope: text(r.row_scope),
    columns: (Array.isArray(r.columns) ? r.columns : []).map((column) => {
      const c = asRecord(column)
      return { key: required(c.key), label: text(c.label), sensitivity: oneOf(c.sensitivity, SENSITIVITIES) }
    }),
    withheld: strings(r.withheld),
  }
}

export function toExport(raw: unknown): ServerExport {
  const r = asRecord(raw)
  return {
    id: required(r.id),
    requestedById: required(r.requested_by_id),
    dataset: required(r.dataset),
    datasetLabel: text(r.dataset_label),
    columns: strings(r.columns),
    format: oneOf(r.format, FORMATS),
    purpose: text(r.purpose),
    sensitivity: oneOf(r.sensitivity, SENSITIVITIES),
    rowCount: count(r.row_count),
    approvalRequired: r.approval_required === true,
    status: oneOf(r.status, EXPORT_STATUSES),
    decisionNote: text(r.decision_note),
    createdAt: text(r.created_at),
    expiresAt: text(r.expires_at),
    downloadCount: count(r.download_count),
  }
}

const textProblem = (value: string, what: string, min: number): string | null => {
  const length = value.trim().length
  if (length < min) return `State ${what} in at least ${min} characters.`
  if (length > MAX_TEXT) return `Keep ${what} to ${MAX_TEXT} characters or fewer.`
  return HIDDEN_CHARACTERS.test(value) ? `Remove hidden or formatting characters from ${what}.` : null
}
export const purposeProblem = (purpose: string) => textProblem(purpose, 'the purpose', MIN_PURPOSE)
export const noteProblem = (note: string) => textProblem(note, 'your reason', MIN_NOTE)

export const OWN_REQUEST = 'Someone else has to decide on an export you asked for.'
export const isOwnRequest = (item: Pick<ServerExport, 'requestedById'>, accountId: string) =>
  item.requestedById.toLowerCase() === accountId.toLowerCase()

const ALREADY_DECIDED = 'Someone has already decided on this export, or it is no longer waiting. The list has been refreshed.'

export function createExportsApi(baseUrl: string) {
  const allow = (action: Action) => assertAllowed(signedInUser, action, { grantExpiresAt: signedInUser.grantExpiresAt })
  const readPage = async <T,>(path: string, cursor: string | null, signal: AbortSignal | undefined, read: (raw: unknown) => T, fallback: string): Promise<CursorPage<T>> => {
    const search = new URLSearchParams({ limit: String(EXPORT_PAGE_SIZE), ...(cursor ? { cursor } : {}) })
    const res = await recordFetch(baseUrl, `${path}?${search.toString()}`, { signal })
    if (!isOk(res)) throw failure(res, fallback)
    return { rows: items(res.body).map(read), nextCursor: str(asRecord(res.body).next_cursor) }
  }

  return {
    async datasets(signal?: AbortSignal): Promise<ExportDataset[]> {
      allow('export.request')
      const res = await recordFetch(baseUrl, '/exports/datasets', { signal })
      if (!isOk(res)) throw failure(res, 'The reports could not be loaded.')
      return items(res.body).map(toDataset)
    },

    listOwn: (cursor: string | null = null, signal?: AbortSignal) =>
      readPage('/exports', cursor, signal, toExport, 'Your exports could not be loaded.'),

    async listWaiting(cursor: string | null = null, signal?: AbortSignal): Promise<CursorPage<ServerExport>> {
      allow('export.approve')
      return readPage('/exports/approvals', cursor, signal, toExport, 'Exports waiting for approval could not be loaded.')
    },

    async create(input: ExportInput, idempotencyKey: string): Promise<ServerExport> {
      allow('export.request')
      const problem = purposeProblem(input.purpose)
      if (problem) throw new UserFacingError(problem)
      const picked = input.dataset.columns.filter((c) => !isSensitive(c) || input.sensitiveColumns.includes(c.key))
      if (picked.length === 0) throw new UserFacingError('Choose at least one column.')
      const body = { dataset: input.dataset.key, format: input.format, purpose: input.purpose.trim(), columns: picked.map((c) => c.key) }
      const res = await recordFetch(baseUrl, '/exports', json('POST', body, idempotencyKey))
      if (res.status === 404) throw new UserFacingError('This report is no longer available to you.')
      if (!isOk(res)) throw failure(res, 'The export could not be requested.')
      return toExport(res.body)
    },

    async decide(
      item: Pick<ServerExport, 'id' | 'requestedById'>,
      decision: 'approve' | 'decline',
      note: string,
      idempotencyKey: string,
    ): Promise<ServerExport> {
      allow('export.approve')
      if (isOwnRequest(item, signedInUser.accountId)) throw new UserFacingError(OWN_REQUEST)
      const problem = noteProblem(note)
      if (problem) throw new UserFacingError(problem)
      const res = await recordFetch(baseUrl, `/exports/${encodeURIComponent(item.id)}/${decision}`, json('POST', { note: note.trim() }, idempotencyKey))
      if (res.status === 404 || res.status === 409) throw new UserFacingError(ALREADY_DECIDED)
      if (!isOk(res)) throw failure(res, 'Your decision could not be saved.')
      return toExport(res.body)
    },

    /** The server checks the person, the step-up and the scope again, and records every download. */
    async download(item: Pick<ServerExport, 'id' | 'dataset' | 'format' | 'createdAt'>): Promise<void> {
      const res = await fileFetch(baseUrl, `/exports/${encodeURIComponent(item.id)}/download`, json('POST', {}))
      if (res.status === 404 || res.status === 409) throw new UserFacingError('This export is no longer available. Ask for a new one.')
      if (!isOk(res) || !res.bytes) throw failure(res, 'This export could not be downloaded.')
      const { ext, mime } = downloadFormats[item.format]
      triggerDownload(`${item.dataset}-${item.createdAt.slice(0, 10)}.${ext}`, new Blob([res.bytes], { type: mime }))
    },
  }
}

export type ExportsApi = ReturnType<typeof createExportsApi>

export const exportsApi: ExportsApi = createExportsApi(apiBaseUrl)
