import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { AccessDenied } from './AccessDenied'
import { denialGuidance, denialReasonOf, parseDenialReason, type AccessDeniedReason } from '@/lib/accessDenial'
import { evaluatePolicy } from '@/lib/permissions'
import { setViewAs, signOutSession } from '@/lib/session'
import { createAuthApi } from '@/lib/authApi'

const render = (reason: AccessDeniedReason) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter>
        <AccessDenied reason={reason} />
      </MemoryRouter>
    </QueryClientProvider>,
  )

const renderAt = (state: unknown, props: { requestsAvailable?: boolean } = {}) =>
  renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[{ pathname: '/access-denied', state }]}>
        <AccessDenied {...props} />
      </MemoryRouter>
    </QueryClientProvider>,
  )

const REASONS = Object.keys(denialGuidance) as AccessDeniedReason[]

describe('AccessDenied', () => {
  afterEach(() => {
    setViewAs(null)
  })

  it.each(REASONS)('shows tailored guidance for %s', (reason) => {
    const html = render(reason)
    expect(html).toContain(denialGuidance[reason].title)
    if (denialGuidance[reason].requestable) expect(html).toContain(denialGuidance[reason].requestLabel)
    else expect(html).not.toContain('Why you need it')
  })

  it('offers no request form to recusal or separation-of-duties refusals', () => {
    expect(denialGuidance['conflict-recusal'].requestable).toBe(false)
    expect(denialGuidance['separation-of-duties'].requestable).toBe(false)
  })

  it.each(REASONS)('reads the %s reason from navigation state', (reason) => {
    expect(renderAt({ reason })).toContain(denialGuidance[reason].title)
  })

  it.each([{ reason: 'admin' }, { reason: '<b>x</b>' }, { reason: 42 }, { reason: '' }, null, 'grant-expired', { reason: ['grant-expired'] }])(
    'falls back to a role refusal for untrusted state %j',
    (state) => {
      expect(renderAt(state)).toContain(denialGuidance['role-denied'].title)
    },
  )

  it('does not show an empty role name', () => {
    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    expect(renderAt(null)).toContain('(<span class="font-medium text-ink">Records steward</span>)')
    signOutSession()
    expect(renderAt(null)).not.toContain('Your role (')
  })

  it('replaces the request form with plain guidance where requests cannot be sent', () => {
    const html = renderAt({ reason: 'grant-expired' }, { requestsAvailable: false })
    expect(html).not.toContain('Why you need it')
    expect(html).toContain('not available yet')
  })

  it('validates reasons against the allowlist', () => {
    expect(parseDenialReason('out-of-scope')).toBe('out-of-scope')
    expect(parseDenialReason('toString')).toBeNull()
    expect(parseDenialReason('__proto__')).toBeNull()
  })

  it('hides the request form from a signed-out visitor', () => {
    signOutSession()
    expect(render('grant-expired')).not.toContain('Why you need it')
  })

  it('submits a renewal request through the auth client', async () => {
    const api = createAuthApi({ apiMode: false, baseUrl: '' })
    const spy = vi.spyOn(api, 'requestAccess')
    const receipt = await api.requestAccess({ kind: denialGuidance['grant-expired'].requestKind, reason: 'Still running term reports', path: '/reports', refusal: 'grant-expired' })
    expect(receipt.status).toBe('submitted')
    expect(spy.mock.calls[0][0].kind).toBe('renewal')
  })
})

describe('denialReasonOf', () => {
  it('maps policy decisions to refusal reasons', () => {
    const steward = { role: 'Records steward', memberId: 'TM-1', scope: [{ kind: 'SCHOOL' as const, schoolName: 'A' }] }
    expect(denialReasonOf(evaluatePolicy(steward, 'beneficiary.edit', { requiredScope: { kind: 'SCHOOL', schoolName: 'B' } }))).toBe('out-of-scope')
    expect(denialReasonOf(evaluatePolicy(steward, 'beneficiary.edit', { grantExpiresAt: '2020-01-01T00:00:00Z' }))).toBe('grant-expired')
    expect(denialReasonOf(evaluatePolicy({ ...steward, role: 'Content editor' }, 'beneficiary.edit'))).toBe('role-denied')
    expect(denialReasonOf({ allowed: false, policyId: 'pol.x.v1:safeguarding-denied', refusal: null })).toBe('safeguarding-required')
    expect(denialReasonOf({ allowed: false, policyId: 'pol.x.v1:conflict-recusal', refusal: null })).toBe('conflict-recusal')
    expect(denialReasonOf({ allowed: false, policyId: 'pol.x.v1:separation-of-duties', refusal: null })).toBe('separation-of-duties')
    expect(denialReasonOf({ allowed: true, policyId: 'pol.x.v1', refusal: null })).toBeNull()
  })
})
