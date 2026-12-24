import { describe, expect, it, vi } from 'vitest'
import { reportMenu } from './reportMenu'
import type { ReportRow } from '@/lib/reports'

const report = { id: 'R-1', name: 'Roster', description: '', area: 'Beneficiaries', period: '2026', records: 3 } as ReportRow

describe('report downloads', () => {
  it('sends the row menu through the same locked, stepped-up download request as the column', () => {
    const request = vi.fn()
    const [item] = reportMenu(request)(report)
    const csv = item.submenu?.find((i) => i.label.toLowerCase().includes('csv'))
    csv?.onClick?.()
    expect(request).toHaveBeenCalledWith(report, 'csv')
  })

})
