import { describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { StepUpMfaForm, StepUpMfaModal } from './StepUpMfaModal'
import { STEP_UP_WINDOW_MINUTES } from '@/lib/authApi'

describe('StepUpMfaForm', () => {
  const render = () =>
    renderToStaticMarkup(<StepUpMfaForm purpose="download this report" onVerified={vi.fn()} onCancel={vi.fn()} api={{ verifyStepUp: vi.fn() }} />)

  it('asks for a 6-digit authenticator code for the stated purpose', () => {
    const html = render()
    expect(html).toContain('To download this report, confirm it is you.')
    expect(html).toContain(`${STEP_UP_WINDOW_MINUTES} minutes`)
    expect(html).toContain('6-digit code from your authenticator app')
    expect(html).toContain('autoComplete="one-time-code"')
    expect(html).toContain('inputMode="numeric"')
    expect(html).toContain('maxLength="6"')
  })

  it('labels the input and offers the recovery-code alternative', () => {
    const html = render()
    const id = /<label for="([^"]+)"/.exec(html)?.[1]
    expect(id).toBeTruthy()
    expect(html).toContain(`id="${id}"`)
    expect(html).toContain('Use a recovery code instead')
  })

  it('keeps Confirm disabled until a code is typed', () => {
    expect(render()).toMatch(/<button[^>]*type="submit"[^>]*disabled=""/)
  })
})

describe('StepUpMfaModal', () => {
  it('renders nothing while closed', () => {
    expect(renderToStaticMarkup(<StepUpMfaModal open={false} onClose={vi.fn()} purpose="export" onVerified={vi.fn()} />)).toBe('')
  })
})
