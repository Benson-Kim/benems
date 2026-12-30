import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { BeneficiarySummary } from '@/lib/beneficiaryList'
import { signInSession, signOutSession } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { BeneficiaryForm } from './BeneficiaryForm'

const opened = { id: 'b-1', version: 4, archivedAt: null, name: 'Amina Test', stage: 'Secondary student', school: 'Hilltop School', level: 'Form 2', county: 'Meru', caseOwner: 'Sam Staff', status: 'Active', birthDetails: 'recorded' } as unknown as BeneficiarySummary
const typed = vi.hoisted(() => ({ date: '', year: '', isHeld: false }))

vi.mock('@/components/ui/SidePanel', () => ({ SidePanel: ({ children }: { children: ReactNode }) => <section>{children}</section> }))
vi.mock('@/features/beneficiaries/born', async (importOriginal) => ({ ...(await importOriginal<typeof import('@/features/beneficiaries/born')>()), noBirth: typed }))
vi.mock('@/components/ui/useStaleSave', () => ({ useStaleSave: () => ({ base: opened, stale: { current: { ...opened, version: 5, birthDetails: 'verified' } } }) }))

beforeEach(() => {
  stubMemoryStorage()
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Sam Staff', initials: 'SS', role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
})
afterEach(signOutSession)

const notice = () =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <BeneficiaryForm beneficiary={opened} onClose={() => undefined} onSaved={() => undefined} />
    </QueryClientProvider>,
  )

it('says that a typed birth date replaces the one confirmed meanwhile, and not that nothing differs', () => {
  expect(notice()).toContain('Their save matches yours in every field')
  typed.date = '2005-03-14'
  const html = notice()
  expect(html).toContain('The date of birth is confirmed from a document now. “Save mine over it” replaces it')
  expect(html).not.toContain('matches yours')
})
