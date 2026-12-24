import { afterEach, describe, expect, it, vi } from 'vitest'
import { isValidElement, type ReactElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { createExportsApi, type ExportDataset, type ServerExport } from '@/lib/exportsApi'
import { createPublicFiguresApi, type Publication, type PublicFigureSet } from '@/lib/publicFiguresApi'
import { signInSession, signOutSession } from '@/lib/session'
import { ServerExports } from './ServerExports'
import { DecisionDialog, DraftActions, ServerPublicFigures } from './ServerPublicFigures'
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

/** The buttons in a component's own output, including a dialog's footer, which markup made without a page leaves out. */
function buttons(node: ReactNode): Map<string, () => void> {
  const found = new Map<string, () => void>()
  const visit = (part: ReactNode): void => {
    if (Array.isArray(part)) return part.forEach(visit)
    if (!isValidElement(part)) return
    const { children, footer, onClick } = (part as ReactElement<{ children?: ReactNode; footer?: ReactNode; onClick?: () => void }>).props
    if (onClick && typeof children === 'string') found.set(children, onClick)
    visit(children)
    visit(footer)
  }
  visit(node)
  return found
}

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
  requestedById: 'someone-else',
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

  it('explains an empty page that has more after it', () => {
    const more = { pages: [{ rows: [], nextCursor: 'next' }], pageParams: [null] }
    const html = render('Leadership coordinator', <ServerExports api={exportsApi} />, { 'server-exports/waiting': more, 'server-exports/own': more })
    expect(html).toContain('None of the newest exports are for you to decide')
    expect(html).toContain('Nothing to show here yet')
    expect(html).not.toContain('Nothing is waiting for you')
  })

  it('offers no decision on an export the person asked for', () => {
    const seed = { 'server-exports/waiting': pages(item({ status: 'awaiting_approval', requestedById: ME })) }
    const html = render('Leadership coordinator', <ServerExports api={exportsApi} />, seed)
    expect(html).toContain('Someone else has to decide')
    expect(html).not.toContain('>Approve<')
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

  it('asks before it publishes or discards, and acts only on the answer', () => {
    const onAsk = vi.fn()
    const actions = buttons(DraftActions({ canPublish: true, ownDraft: false, busy: false, onAsk }))
    actions.get('Publish')?.()
    actions.get('Discard')?.()
    expect(onAsk.mock.calls).toEqual([['publish'], ['discard']])

    const answers = { onConfirm: vi.fn(), onCancel: vi.fn() }
    const publish = buttons(DecisionDialog({ open: true, decision: 'publish', title: 'Graduates', ...answers }))
    publish.get('Cancel')?.()
    expect(answers.onCancel).toHaveBeenCalledOnce()
    expect(answers.onConfirm).not.toHaveBeenCalled()
    publish.get('Publish figures')?.()
    buttons(DecisionDialog({ open: true, decision: 'discard', title: 'Graduates', ...answers })).get('Discard draft')?.()
    expect(answers.onConfirm.mock.calls).toEqual([['publish'], ['discard']])
  })

  it('explains a page without drafts that has more after it', () => {
    const more = { pages: [{ rows: [], nextCursor: 'next' }], pageParams: [null] }
    const html = render('Leadership coordinator', <ServerPublicFigures api={figuresApi} />, { 'public-figures/drafts': more })
    expect(html).toContain('None of the newest figures are drafts')
    expect(html).not.toContain('No draft is waiting')
  })
})
