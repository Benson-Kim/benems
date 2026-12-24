import { describe, expect, it, vi } from 'vitest'
import { documentDownloadItem, documentDownloadItems } from './downloadItems'
import { downloadAs } from '@/lib/download'

vi.mock('@/lib/download', async (original) => ({ ...(await original<typeof import('@/lib/download')>()), downloadAs: vi.fn() }))

const doc = { name: 'Term 1 report.pdf', category: 'Report card', uploadedBy: 'Amina', date: '12 Mar 2026', size: '1.2 MB' }

describe('documentDownloadItems', () => {
  it('sends every details download through the step-up gate before it saves anything', () => {
    const held: Array<() => void | Promise<void>> = []
    const items = documentDownloadItems(doc, (action) => void held.push(action))
    for (const item of items) item.onClick?.()
    expect(held).toHaveLength(3)
    expect(downloadAs).not.toHaveBeenCalled()

    for (const action of held) void action()
    expect(vi.mocked(downloadAs).mock.calls.map(([d, format]) => [d.fileBase, format])).toEqual([
      ['term-1-report-details', 'pdf'],
      ['term-1-report-details', 'word'],
      ['term-1-report-details', 'json'],
    ])
  })

  it('opens the original file directly, since viewing it is not a records download', () => {
    const gate = vi.fn()
    const onOriginal = vi.fn()
    const [original] = documentDownloadItem(doc, gate, onOriginal).submenu ?? []
    original.onClick?.()
    expect(onOriginal).toHaveBeenCalledOnce()
    expect(gate).not.toHaveBeenCalled()
  })
})
