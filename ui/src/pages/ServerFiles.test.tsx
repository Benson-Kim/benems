import { afterEach, describe, expect, it } from 'vitest'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { createExportsApi, type ExportDataset, type ServerExport } from '@/lib/exportsApi'
import { createPublicFiguresApi, type Publication, type PublicFigureSet } from '@/lib/publicFiguresApi'
import { signInSession, signOutSession } from '@/lib/session'
import { nextLook } from './exportPolling'
import { ServerExports } from './ServerExports'
import { ServerPublicFigures } from './ServerPublicFigures'
import { ServerReports } from './ServerReports'

const ME = '3f2b8c1e-6a4d-4e2b-9c1f-0a1b2c3d4e5f'
const exportsApi = createExportsApi('')
const figuresApi = createPublicFiguresApi('')

function render(role: string, page: ReactNode, seed: Record<string, unknown> = {}, url = '/') {
  signInSession({ memberId: 'TM-0001', accountId: ME, name: 'Amina Wanjiru', initials: 'AW', role, scope: [{ kind: 'ORGANIZATION' }], grantExpiresAt: null })
  const client = new QueryClient()
  for (const [key, value] of Object.entries(seed)) client.setQueryData(key.split('/'), value)
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[url]}>{page}</MemoryRouter>
    </QueryClientProvider>,
  )
}
const pages = <T,>(...rows: T[]) => ({ pages: [{ rows, nextCursor: null }], pageParams: [null] })
afterEach(() => signOutSession())

const dataset = (key: string, over: Partial<ExportDataset> = {}): ExportDataset => ({
  key,
  label: `Report ${key}`,
  rowScope: `Rows of ${key}`,
  columns: [
    { key: 'name', label: 'Name', sensitivity: 'personal' },
    { key: 'health', label: 'Health', sensitivity: 'sensitive' },
  ],
  withheld: ['Phone numbers'],
  ...over,
})
const item = (over: Partial<ServerExport> = {}): ServerExport => ({
  id: 'x-1',
  dataset: 'a',
  datasetLabel: 'Report a',
  columns: ['Name'],
  format: 'csv',
  purpose: 'For the <b>board</b> meeting',
  sensitivity: 'personal',
  rowCount: 120,
  approvalRequired: true,
  status: 'ready',
  decisionNote: '',
  createdAt: '2026-03-04T08:00:00Z',
  expiresAt: '2026-03-05T08:00:00Z',
  downloadCount: 0,
  ...over,
})

describe('ServerExports', () => {
  it('opens on the report it was linked to and offers sensitive columns unticked', () => {
    const html = render('Records steward', <ServerExports api={exportsApi} />, { 'export-datasets': [dataset('a'), dataset('b')] }, '/exports?report=b')
    expect(html).toContain('Rows of b')
    expect(html).not.toContain('Rows of a')
    expect(html).toContain('Health')
    expect(html).not.toContain('checked=""')
  })

  it('offers a download only for a file that is ready, and shows the purpose as text', () => {
    const ready = render('Records steward', <ServerExports api={exportsApi} />, { 'server-exports/own': pages(item()) })
    expect(ready).toContain('>Download<')
    expect(ready).toContain('For the &lt;b&gt;board&lt;/b&gt; meeting')
    for (const status of ['awaiting_approval', 'queued', 'processing', 'declined', 'failed', 'expired'] as const) {
      const html = render('Records steward', <ServerExports api={exportsApi} />, { 'server-exports/own': pages(item({ status })) })
      expect(html).not.toContain('>Download<')
    }
  })

  it('keeps looking while a file is written or a decision is due, and stops after that', () => {
    expect(nextLook([{ status: 'ready' }, { status: 'awaiting_approval' }, { status: 'queued' }])).toBe(5_000)
    expect(nextLook([{ status: 'ready' }, { status: 'awaiting_approval' }])).toBe(30_000)
    expect(nextLook([{ status: 'ready' }, { status: 'declined' }])).toBe(false)
  })

  it('shows waiting exports only to people who can approve', () => {
    const seed = { 'server-exports/waiting': pages(item({ status: 'awaiting_approval' })) }
    const approver = render('Leadership coordinator', <ServerExports api={exportsApi} />, seed)
    expect(approver).toContain('>Approve<')
    expect(approver).toContain('>Decline<')
    expect(render('Scholarship coordinator', <ServerExports api={exportsApi} />, seed)).not.toContain('Waiting for your approval')
  })
})

describe('ServerReports', () => {
  it('links each report to its export form', () => {
    const html = render('Records steward', <ServerReports api={exportsApi} />, { 'export-datasets': [dataset('a b')] })
    expect(html).toContain('href="/exports?report=a+b"')
    expect(html).toContain('Health (sensitive)')
  })

  it('tells a role without export where to look instead', () => {
    const html = render('Content editor', <ServerReports api={exportsApi} />, { 'export-datasets': [dataset('a')] })
    expect(html).toContain('cannot export reports')
    expect(html).not.toContain('Report a')
  })
})

describe('ServerPublicFigures', () => {
  const figures: PublicFigureSet = {
    source: 'graduates',
    title: 'Graduates',
    coverage: 'Everyone who completed the programme',
    definitionVersion: '1',
    asOf: '2026-03-04T08:00:00Z',
    publishedAt: null,
    total: { label: 'Total', text: 'Suppressed' },
    tables: [
      { key: 'year', title: 'By year', definition: '', cells: [{ label: '2024', text: '12' }] },
      { key: 'county', title: 'By county', definition: '', cells: [] },
    ],
  }
  const draft = (preparedById: string): Publication => ({ id: 'p-1', status: 'draft', preparedById, expiresAt: null, figures })

  it('shows published figures to every reader without the drafts', () => {
    const html = render('US board liaison', <ServerPublicFigures api={figuresApi} />, { 'public-figures/published': { smallestGroup: 5, sets: [figures] } })
    expect(html).toContain('Suppressed')
    expect(html).toContain('Every group is suppressed.')
    expect(html).not.toContain('Drafts')
  })

  it('never lets someone publish the figures they prepared', () => {
    const own = render('Leadership coordinator', <ServerPublicFigures api={figuresApi} />, { 'public-figures/drafts': pages(draft(ME)) })
    expect(own).not.toContain('>Publish<')
    expect(own).toContain('Someone else has to publish')
    const others = render('Leadership coordinator', <ServerPublicFigures api={figuresApi} />, { 'public-figures/drafts': pages(draft('someone-else')) })
    expect(others).toContain('>Publish<')
  })
})
