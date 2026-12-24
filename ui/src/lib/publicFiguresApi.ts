import { apiBaseUrl, recordFetch } from './apiClient'
import { asRecord, failure, isOk, items, json, str, text } from './authHttp'
import { UserFacingError } from './errors'
import type { CursorPage } from './exportsApi'
import { assertAllowed, can, type Action } from './permissions'
import { withQuery } from './serverRecords'
import { signedInUser } from './session'

export interface PublicFigure {
  label: string
  /** What to show: the number, or the one label every hidden figure carries. */
  text: string
}

export interface PublicFigureTable {
  key: string
  title: string
  definition: string
  cells: PublicFigure[]
}

export interface PublicFigureSet {
  source: string
  title: string
  coverage: string
  definitionVersion: string
  asOf: string
  publishedAt: string | null
  total: PublicFigure
  tables: PublicFigureTable[]
}

export interface Publication {
  id: string
  status: 'draft' | 'published' | 'discarded'
  preparedById: string
  expiresAt: string | null
  figures: PublicFigureSet
}

export interface PublicationSource {
  key: string
  title: string
  coverage: string
}

const unreadable = () => new UserFacingError('The server returned figures this app cannot read.')
const required = (value: unknown): string => {
  const found = str(value)
  if (!found) throw unreadable()
  return found
}

const toFigure = (raw: unknown): PublicFigure => {
  const r = asRecord(raw)
  return { label: text(r.label), text: required(r.text) }
}

export function toFigureSet(raw: unknown): PublicFigureSet {
  const r = asRecord(raw)
  if (!Array.isArray(r.tables)) throw unreadable()
  return {
    source: required(r.source),
    title: text(r.title),
    coverage: text(r.coverage),
    definitionVersion: text(r.definition_version),
    asOf: required(r.as_of),
    publishedAt: str(r.published_at),
    total: toFigure(r.total),
    tables: r.tables.map((table) => {
      const t = asRecord(table)
      return { key: required(t.key), title: text(t.title), definition: text(t.definition), cells: items(t.cells).map(toFigure) }
    }),
  }
}

export function toPublication(raw: unknown): Publication {
  const r = asRecord(raw)
  if (r.status !== 'draft' && r.status !== 'published' && r.status !== 'discarded') throw unreadable()
  return { id: required(r.id), status: r.status, preparedById: text(r.prepared_by_id), expiresAt: str(r.expires_at), figures: toFigureSet(r.figures) }
}

const CHANGED = 'These figures were already published, discarded or replaced. The list has been refreshed.'

export function createPublicFiguresApi(baseUrl: string) {
  const allow = (action: Action) => assertAllowed(signedInUser, action, { grantExpiresAt: signedInUser.grantExpiresAt })
  const settle = async (id: string, step: 'publish' | 'discard', idempotencyKey: string, fallback: string): Promise<Publication> => {
    const res = await recordFetch(baseUrl, `/publications/${encodeURIComponent(id)}/${step}`, json('POST', {}, idempotencyKey))
    if (res.status === 404 || res.status === 409) throw new UserFacingError(CHANGED)
    if (!isOk(res)) throw failure(res, fallback)
    return toPublication(res.body)
  }

  return {
    async published(signal?: AbortSignal): Promise<{ smallestGroup: number; sets: PublicFigureSet[] }> {
      const res = await recordFetch(baseUrl, '/public-figures', { signal })
      if (!isOk(res)) throw failure(res, 'The public figures could not be loaded.')
      const smallest = asRecord(res.body).smallest_group
      if (typeof smallest !== 'number') throw unreadable()
      return { smallestGroup: smallest, sets: items(res.body).map(toFigureSet) }
    },

    async list(cursor: string | null = null, signal?: AbortSignal): Promise<CursorPage<Publication>> {
      const res = await recordFetch(baseUrl, withQuery('/publications', { cursor }), { signal })
      if (!isOk(res)) throw failure(res, 'Drafts could not be loaded.')
      return { rows: items(res.body).map(toPublication), nextCursor: str(asRecord(res.body).next_cursor) }
    },

    async sources(signal?: AbortSignal): Promise<PublicationSource[]> {
      allow('publication.prepare')
      const res = await recordFetch(baseUrl, '/publications/sources', { signal })
      if (!isOk(res)) throw failure(res, 'The list of figures could not be loaded.')
      return items(res.body).map((raw) => {
        const r = asRecord(raw)
        return { key: required(r.key), title: text(r.title), coverage: text(r.coverage) }
      })
    },

    async prepare(source: string, idempotencyKey: string): Promise<Publication> {
      allow('publication.prepare')
      const res = await recordFetch(baseUrl, '/publications', json('POST', { source }, idempotencyKey))
      if (!isOk(res)) throw failure(res, 'The figures could not be prepared.')
      return toPublication(res.body)
    },

    async publish(id: string, idempotencyKey: string): Promise<Publication> {
      allow('publication.publish')
      return settle(id, 'publish', idempotencyKey, 'The figures could not be published.')
    },

    async discard(id: string, idempotencyKey: string): Promise<Publication> {
      if (!can(signedInUser, 'publication.prepare', { grantExpiresAt: signedInUser.grantExpiresAt })) allow('publication.publish')
      return settle(id, 'discard', idempotencyKey, 'The draft could not be discarded.')
    },
  }
}

export type PublicFiguresApi = ReturnType<typeof createPublicFiguresApi>

export const publicFiguresApi: PublicFiguresApi = createPublicFiguresApi(apiBaseUrl)
