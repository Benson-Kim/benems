import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ReactElement, ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { showEducation } from '@/lib/educationStore'
import type { AcademicRecord } from '@/lib/educationTypes'
import { showFamilyState } from '@/lib/familyStore'
import type { FamilyNoteEntry } from '@/lib/familyTypes'
import { signInSession, signedInUser } from '@/lib/session'
import { stubServer } from '@/lib/testServer'
import { stubMemoryStorage } from '@/lib/testStorage'
import { mayArchiveEntry } from '@/features/beneficiaries/entryAccess'
import { FamilyNotesCard } from '@/components/family/FamilyNotesCard'
import { DemoFigures } from '@/components/ui/DemoFigures'
import { BeneficiaryForm } from '@/components/beneficiary/BeneficiaryForm'
import { BeneficiaryRecordHeader } from '@/components/beneficiary/BeneficiaryRecordHeader'
import { BeneficiaryRecords } from '@/components/beneficiary/BeneficiaryRecords'
import { AcademicRecordDetails } from './AcademicRecordDetails'
import { AddEditFamilyMember } from './AddEditFamilyMember'
import { AddFamilyNote } from './AddFamilyNote'
import { AddObservation } from './AddObservation'
import { EditAcademicRecord } from './EditAcademicRecord'
import { EducationTab } from './EducationTab'
import { FamilyTab } from './FamilyTab'
import { OverviewTab } from './OverviewTab'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const ID = '6f1c0a52-0000-4000-8000-000000000001'

const record: AcademicRecord = {
  id: 'r2',
  version: 2,
  beneficiaryId: ID,
  academicYear: '2025',
  level: 'Form 2',
  term: 'Term 1',
  recordDate: '01 Apr 2025',
  recordedBy: 'Sam Staff',
  subjectsRecorded: 8,
  averageGrade: 'B',
  gradeLabel: 'Very Good',
  gradePoints: null,
  position: 0,
  totalInClass: 0,
}

function render(element: ReactElement, path = '/', routePath = '*', client = new QueryClient()) {
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={routePath} element={element} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

vi.mock('@/components/ui/SidePanel', () => ({ SidePanel: ({ children }: { children: ReactNode }) => children }))

/** The form for a new beneficiary while the list of schools is on its way, or after it failed. */
function schoolField(status: 'pending' | 'error') {
  const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } })
  client.getQueryCache().build(client, { queryKey: ['school-choices'] }).setState({ status, error: status === 'error' ? new Error('offline') : null })
  return render(<BeneficiaryForm onClose={() => undefined} onSaved={() => undefined} />, '/', '*', client)
}

beforeEach(async () => {
  stubMemoryStorage()
  signInSession({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }], memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS' })
  stubServer({
    [`GET /beneficiaries/${ID}`]: {
      body: {
        id: ID,
        kh_code: 'KH-1001',
        full_name: 'Amina Test',
        stage: 'Secondary student',
        status: 'Active',
        school_id: 's1',
        school_name: 'Hilltop School',
        level: 'Form 2',
        county: 'Meru',
        case_owner: 'Sam Staff',
        last_contact_on: null,
        version: 4,
        archived_at: null,
        archive_reason: '',
      },
    },
  })
  await beneficiaryStore.refreshOne(ID)
  showEducation(ID, [record], { r2: [] })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('record screens against the server', () => {
  it('waits for the server before showing records', () => {
    const html = render(
      <BeneficiaryRecords part="education" beneficiaryId={ID}>
        <p>inside</p>
      </BeneficiaryRecords>,
    )
    expect(html).toContain('Loading records')
    expect(html).not.toContain('inside')
  })

  it('keeps an open form when a refresh fails, and shows only the problem before the first load', () => {
    const at = (data: true | undefined) => {
      const client = new QueryClient()
      client
        .getQueryCache()
        .build(client, { queryKey: ['beneficiary-records', ID, 'education'] })
        .setState({ data, status: 'error', error: new Error('offline'), dataUpdatedAt: Date.now() })
      return render(
        <BeneficiaryRecords part="education" beneficiaryId={ID}>
          <p>typed text</p>
        </BeneficiaryRecords>,
        '/',
        '*',
        client,
      )
    }
    expect(at(true)).toContain('typed text')
    expect(at(true)).toContain('could not be loaded')
    expect(at(undefined)).not.toContain('typed text')
  })

  it('shows a family member exactly as stored', () => {
    const member = { id: 'm1', version: 1, name: 'Rose Parent', initials: 'RP', relationship: 'Guardian aunt', phone: '+44 7700 900123', gender: 'Non-binary', status: 'Active' as const }
    showFamilyState(ID, { members: [member], notes: [], documents: [], primaryContact: 'None assigned' })
    const html = render(<AddEditFamilyMember />, `/family/member/edit?beneficiary=${ID}&member=m1`)
    expect(html).toContain('+44 7700 900123')
    expect(html).toContain('Non-binary')
    expect(html).toContain('Guardian aunt')
  })

  it.each([
    [undefined, 'Date of birth (optional)', 'Year of birth'],
    ['missing', 'Date of birth (optional)', 'Not recorded yet.'],
    ['recorded', 'Correct the date of birth', 'shown only to those who confirm ages'],
    ['verified', 'Correct the date of birth', 'It then has to be confirmed again.'],
  ] as const)('asks for a birth date, and says when one is %s', (birthDetails, label, hint) => {
    const known = beneficiaryStore.get(ID)
    const html = render(<BeneficiaryForm beneficiary={birthDetails && known ? { ...known, birthDetails } : undefined} onClose={() => undefined} onSaved={() => undefined} />)
    expect(html).toContain(label)
    expect(html).toContain(hint)
  })

  it('offers no reminder that nobody would send', () => {
    expect(render(<AddFamilyNote />, `/family/note?beneficiary=${ID}`)).not.toContain('Reminder')
  })

  it('corrects a term with a reason and keeps the term itself fixed', () => {
    const html = render(<EditAcademicRecord />, `/education/r2/edit?beneficiary=${ID}`, '/education/:recordId/edit')
    expect(html).toContain('Reason for the change')
    expect(html).toContain('KH-1001')
    expect(html).not.toContain(`>${ID}<`)
  })

  it('identifies a student by code to staff who cannot open the profile', () => {
    const html = render(<BeneficiaryRecordHeader beneficiaryId={ID} header={null} />)
    expect(html).toContain('KH-1001')
    expect(html).not.toContain(ID)
  })

  it('shows no points total for a term recorded without points', () => {
    const html = render(<AcademicRecordDetails />, `/education/r2?beneficiary=${ID}`, '/education/:recordId')
    expect(html).toContain('Grade Points')
    expect(html).not.toContain('— /')
  })

  it('records a new term without asking for a reason', () => {
    const html = render(<EditAcademicRecord />, `/education/new?beneficiary=${ID}`, '/education/new')
    expect(html).toContain('Add Academic Record')
    expect(html).not.toContain('Reason for the change')
  })

  it('offers no upload, import or attachment the server would lose', () => {
    showFamilyState(ID, { members: [], notes: [], documents: [], primaryContact: 'None assigned' })
    const education = render(<EducationTab beneficiaryId={ID} beneficiaryName="Amina Test" />)
    expect(education).toContain('Add Record')
    expect(education).not.toContain('Import Data')
    expect(render(<FamilyTab beneficiaryId={ID} beneficiaryName="Amina Test" />)).not.toContain('Family Documents')
    const observation = render(<AddObservation />, `/education/r2/observations/new?beneficiary=${ID}`, '/education/:recordId/observations/new')
    expect(observation).toContain('<form')
    expect(observation).not.toContain('Attachments')
  })

  it('offers to archive a note or an observation only to its author and those who oversee records', () => {
    const signIn = (role: string) =>
      signInSession({ role, scope: [{ kind: 'ORGANIZATION' }], memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS' })
    signIn('Scholarship coordinator')
    expect(mayArchiveEntry(signedInUser, { authorId: 'a-1' })).toBe(true)
    expect(mayArchiveEntry(signedInUser, { authorId: 'a-2' })).toBe(false)
    expect(mayArchiveEntry(signedInUser, {})).toBe(false)
    for (const role of ['System Admin', 'Leadership coordinator', 'Records steward']) {
      signIn(role)
      expect(mayArchiveEntry(signedInUser, { authorId: 'a-2' })).toBe(true)
    }
  })

  it('leaves the archive action off the notes it is not offered for', () => {
    const note = (id: string, authorId: string) => ({ id, authorId, text: id, author: 'Sam Staff', timestamp: '01 Apr 2025' })
    const actions = (notes: FamilyNoteEntry[]) =>
      render(<FamilyNotesCard notes={notes} canDeleteNote={(n) => n.authorId === 'a-1'} onDeleteNote={() => undefined} />).split('aria-label="Note actions"').length - 1
    expect(actions([note('n1', 'a-1'), note('n2', 'a-2')])).toBe(1)
  })

  it('waits for the schools instead of offering an empty list', () => {
    expect(schoolField('pending')).toContain('Loading schools…')
    expect(schoolField('pending')).not.toContain('could not be loaded')
    expect(schoolField('error')).toContain('The schools could not be loaded.')
  })

  it('claims nothing is missing or overdue when the server keeps no such record', async () => {
    const beneficiary = beneficiaryStore.get(ID)!
    const html = render(<OverviewTab beneficiary={beneficiary} onOpenTab={() => undefined} />)
    expect(html).toContain('No contact yet')
    expect(html).not.toMatch(/not received|overdue|Needs attention|Nothing needs/i)
  })

  it('replaces sample figures with a plain statement', () => {
    const html = render(
      <DemoFigures title="Engagement">
        <p>42 visits</p>
      </DemoFigures>,
    )
    expect(html).toContain('not kept on the server yet')
    expect(html).not.toContain('42 visits')
  })
})
