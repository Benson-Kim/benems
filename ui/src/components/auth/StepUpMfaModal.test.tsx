import { afterEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { PasswordReauthForm, StepUpMfaForm, StepUpMfaModal } from './StepUpMfaModal'
import { STEP_UP_WINDOW_MINUTES } from '@/lib/authApi'
import { AccessBudgetExceededError, PasswordReauthRequiredError, StepUpRequiredError, UserFacingError } from '@/lib/errors'
import { setViewAs, signInSession } from '@/lib/session'
import { runWithStepUp } from '@/lib/stepUpRetry'

describe('StepUpMfaForm', () => {
  afterEach(() => setViewAs(null))

  const signInWith = (flags: { requiresPasskey: boolean; mustEnrollMfa: boolean }) =>
    signInSession({ memberId: 'TM-0042', name: 'Amina Wanjiru', initials: 'AW', role: 'System Admin', scope: [{ kind: 'ORGANIZATION' }], ...flags })

  const render = () =>
    renderToStaticMarkup(
      <StepUpMfaForm purpose="download this report" onVerified={vi.fn()} onCancel={vi.fn()} api={{ verifyStepUp: vi.fn(), verifyStepUpWithPasskey: vi.fn() }} />,
    )

  it('writes the purpose as part of its sentence, and says whom to ask without the app', () => {
    const html = renderToStaticMarkup(<StepUpMfaForm purpose="Change who sits on a committee" onVerified={vi.fn()} onCancel={vi.fn()} api={{ verifyStepUp: vi.fn(), verifyStepUpWithPasskey: vi.fn() }} />)
    expect(html).toContain('To change who sits on a committee, confirm it is you.')
    expect(html).toContain('ask an administrator to reset it')
  })

  it('asks for a 6-digit authenticator code for the stated purpose', () => {
    const html = render()
    expect(html).toContain('To download this report, confirm it is you.')
    expect(html).toContain(`${STEP_UP_WINDOW_MINUTES} minutes`)
    expect(html).toContain('6-digit code from your authenticator app')
    expect(html).toContain('autoComplete="one-time-code"')
    expect(html).toContain('inputMode="numeric"')
    expect(html).toContain('spellCheck="false"')
    expect(html).toContain('maxLength="6"')
  })

  it('offers a passkey and never a password', () => {
    const html = render()
    expect(html).toContain('Use a passkey')
    expect(html).not.toContain('type="password"')
    expect(html).not.toMatch(/password/i)
  })

  it('labels the input, marks the busy state and never offers a recovery code', () => {
    const html = render()
    const id = /<label for="([^"]+)"/.exec(html)?.[1]
    expect(id).toBeTruthy()
    expect(html).toContain(`id="${id}"`)
    expect(html).toContain('aria-busy="false"')
    expect(html).not.toMatch(/recovery code/i)
  })

  it('keeps Confirm disabled until a code is typed', () => {
    expect(render()).toMatch(/<button[^>]*type="submit"[^>]*disabled=""/)
  })

  it('offers only a passkey to a person whose required passkey is enrolled', () => {
    signInWith({ requiresPasskey: true, mustEnrollMfa: false })
    const html = render()
    expect(html).toContain('Use a passkey')
    expect(html).toContain('an authenticator app code is not accepted here')
    expect(html).toContain('Cancel')
    expect(html).not.toContain('<input')
    expect(html).not.toContain('type="submit"')
  })

  it.each([
    { requiresPasskey: true, mustEnrollMfa: true },
    { requiresPasskey: false, mustEnrollMfa: true },
    { requiresPasskey: false, mustEnrollMfa: false },
  ])('still takes an app code for %o', (flags) => {
    signInWith(flags)
    const html = render()
    expect(html).toContain('6-digit code from your authenticator app')
    expect(html).toMatch(/type="submit"/)
  })
})

describe('StepUpMfaModal', () => {
  it('renders nothing while closed', () => {
    expect(renderToStaticMarkup(<StepUpMfaModal open={false} onClose={vi.fn()} purpose="export" onVerified={vi.fn()} />)).toBe('')
  })
})

describe('runWithStepUp', () => {
  const controls = (recent: boolean) => {
    const asked: Array<() => void | Promise<void>> = []
    return {
      asked,
      clearStepUp: vi.fn(),
      hasRecentStepUp: () => recent,
      ask(then: () => void | Promise<void>) {
        asked.push(then)
      },
    }
  }

  it('can try first and ask only when the server refuses', async () => {
    const c = controls(false)
    const ok = vi.fn()
    await runWithStepUp(ok, c, { askFirst: false })
    expect(ok).toHaveBeenCalledTimes(1)
    expect(c.asked).toHaveLength(0)
    const refused = vi.fn().mockRejectedValueOnce(new StepUpRequiredError()).mockResolvedValueOnce(undefined)
    await runWithStepUp(refused, c, { askFirst: false })
    expect(c.asked).toHaveLength(1)
    await c.asked[0]()
    expect(refused).toHaveBeenCalledTimes(2)
  })

  it('runs at once while the window is open', async () => {
    const c = controls(true)
    const action = vi.fn()
    await runWithStepUp(action, c)
    expect(action).toHaveBeenCalledOnce()
    expect(c.asked).toHaveLength(0)
  })

  it('holds the action until the check passes', async () => {
    const c = controls(false)
    const action = vi.fn()
    await runWithStepUp(action, c)
    expect(action).not.toHaveBeenCalled()
    await c.asked[0]()
    expect(action).toHaveBeenCalledOnce()
  })

  it('opens the check and retries once when the server says step-up is required', async () => {
    const c = controls(true)
    const action = vi.fn().mockRejectedValueOnce(new StepUpRequiredError()).mockResolvedValueOnce(undefined)
    await runWithStepUp(action, c)
    expect(c.clearStepUp).toHaveBeenCalled()
    expect(c.asked).toHaveLength(1)
    await c.asked[0]()
    expect(action).toHaveBeenCalledTimes(2)
  })

  it('does not loop when the server refuses again after the check', async () => {
    const c = controls(true)
    const action = vi.fn().mockRejectedValue(new StepUpRequiredError())
    await runWithStepUp(action, c)
    await expect(c.asked[0]()).rejects.toBeInstanceOf(StepUpRequiredError)
    expect(c.asked).toHaveLength(1)
    expect(action).toHaveBeenCalledTimes(2)
  })

  it('leaves an access budget refusal to the transport check and does not ask again', async () => {
    const c = controls(true)
    const action = vi.fn().mockRejectedValue(new AccessBudgetExceededError('day', 200))
    await expect(runWithStepUp(action, c)).rejects.toBeInstanceOf(AccessBudgetExceededError)
    expect(c.asked).toHaveLength(0)
    expect(action).toHaveBeenCalledOnce()
  })

  it('hands the server refusal to the check, so a password-only request can be told apart', async () => {
    const c = controls(true)
    const refusal = new PasswordReauthRequiredError()
    const reasons: unknown[] = []
    const action = vi.fn().mockRejectedValueOnce(refusal).mockResolvedValueOnce(undefined)
    await runWithStepUp(action, { ...c, ask: (then, reason) => { reasons.push(reason); c.ask(then) } })
    expect(reasons).toEqual([refusal])
  })

  it('asks for the password alone without offering a second factor', () => {
    const html = renderToStaticMarkup(<PasswordReauthForm purpose="set up your passkey" onVerified={vi.fn()} onCancel={vi.fn()} api={{ reauthenticateWithPassword: vi.fn() }} />)
    expect(html).toContain('type="password"')
    expect(html).not.toContain('Use a passkey')
    expect(html).not.toContain('recovery code')
  })

  it('shows why the server asked again', () => {
    const html = renderToStaticMarkup(
      <StepUpMfaForm purpose="open this record" notice={new AccessBudgetExceededError('hour', 40).message} onVerified={vi.fn()} onCancel={vi.fn()} api={{ verifyStepUp: vi.fn(), verifyStepUpWithPasskey: vi.fn() }} />,
    )
    expect(html).toContain('opened a lot of sensitive records in the last hour')
  })

  it('passes other errors through untouched', async () => {
    const c = controls(true)
    await expect(runWithStepUp(vi.fn().mockRejectedValue(new UserFacingError('No.')), c)).rejects.toThrow('No.')
    expect(c.asked).toHaveLength(0)
  })
})
