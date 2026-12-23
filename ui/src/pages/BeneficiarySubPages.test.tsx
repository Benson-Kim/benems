import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import type { ReactElement } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { AddEditFamilyMember } from './AddEditFamilyMember'
import { AddFamilyMemberNote } from './AddFamilyMemberNote'
import { AddFamilyNote } from './AddFamilyNote'
import { AcademicRecordDetails } from './AcademicRecordDetails'
import { UploadReportCard } from './UploadReportCard'
import { listAcademicRecords } from '@/lib/educationStore'
import { setViewAs } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'

const DEMO = 'BEN-2025-000123'

function render(path: string, routePath: string, element: ReactElement) {
  return renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={routePath} element={element} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  stubMemoryStorage()
})

afterEach(() => {
  setViewAs(null)
  vi.unstubAllGlobals()
})

describe('family pages for a missing beneficiary', () => {
  it.each([
    ['/family/member/new?beneficiary=BEN-0000-MISSING', '/family/member/new', <AddEditFamilyMember />],
    ['/family/member/edit?beneficiary=BEN-0000-MISSING&member=fm-1', '/family/member/edit', <AddEditFamilyMember />],
    ['/family/member-note?beneficiary=BEN-0000-MISSING', '/family/member-note', <AddFamilyMemberNote />],
    ['/family/note?beneficiary=BEN-0000-MISSING', '/family/note', <AddFamilyNote />],
  ])('renders not found for %s', (path, routePath, element) => {
    const html = render(path, routePath, element)
    expect(html).toContain('Beneficiary not found')
    expect(html).toContain('BEN-0000-MISSING')
    expect(html).not.toContain('<form')
  })

  it('renders not found when no beneficiary ID is given', () => {
    const html = render('/family/note', '/family/note', <AddFamilyNote />)
    expect(html).toContain('No beneficiary ID was provided')
  })

  it('renders the form for a real beneficiary', () => {
    const html = render(`/family/note?beneficiary=${DEMO}`, '/family/note', <AddFamilyNote />)
    expect(html).not.toContain('Beneficiary not found')
    expect(html).toContain('John Kamau')
  })
})

describe('education pages for a school liaison', () => {
  const liaison = () => setViewAs({ role: 'School liaison', scope: [{ kind: 'SCHOOL', schoolName: 'Muthara Mixed Day (MMDSS)' }] })

  it('shows only the beneficiary ID, never the profile', () => {
    const recordId = listAcademicRecords(DEMO)[0].id
    liaison()
    for (const [path, routePath, element] of [
      [`/education/${recordId}?beneficiary=${DEMO}`, '/education/:recordId', <AcademicRecordDetails />],
      [`/education/${recordId}/upload-report-card?beneficiary=${DEMO}`, '/education/:recordId/upload-report-card', <UploadReportCard />],
    ] as const) {
      const html = render(path, routePath, element)
      expect(html).toContain('Beneficiary ID: <span')
      expect(html).toContain(DEMO)
      expect(html).not.toContain('John Kamau')
      expect(html).not.toContain('Kiambu')
      expect(html).not.toContain('Beneficiary not found')
    }
  })

  it('shows the full header to staff with Beneficiaries access', () => {
    const recordId = listAcademicRecords(DEMO)[0].id
    const html = render(`/education/${recordId}?beneficiary=${DEMO}`, '/education/:recordId', <AcademicRecordDetails />)
    expect(html).toContain('John Kamau')
    expect(html).not.toContain('Beneficiary ID: <span')
  })
})
