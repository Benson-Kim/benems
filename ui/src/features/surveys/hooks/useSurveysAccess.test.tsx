import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, expect, it } from 'vitest'
import { signInSession, signOutSession, type SessionIdentity } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { useSurveysAccess } from './useSurveysAccess'

beforeEach(stubMemoryStorage)
afterEach(signOutSession)

function Shared({ by }: Readonly<{ by: 'ORGANIZATION' | 'SCHOOL' }>) {
  return useSurveysAccess().canChange({ scope_type: by }) ? 'open to change' : 'read only'
}

const shown = (scope: SessionIdentity['scope'], by: 'ORGANIZATION' | 'SCHOOL') => {
  signInSession({ memberId: 'm-1', accountId: 'a-1', name: 'Amani Test', initials: 'AT', role: 'Mentor or survey coordinator', scope })
  return renderToStaticMarkup(<Shared by={by} />)
}

it('leaves what the whole organization shares to those whose access covers all of it', () => {
  expect(shown([{ kind: 'ORGANIZATION' }], 'ORGANIZATION')).toBe('open to change')
  expect(shown([{ kind: 'SCHOOL', schoolName: 'Hilltop School' }], 'ORGANIZATION')).toBe('read only')
  expect(shown([{ kind: 'SCHOOL', schoolName: 'Hilltop School' }], 'SCHOOL')).toBe('open to change')
})
