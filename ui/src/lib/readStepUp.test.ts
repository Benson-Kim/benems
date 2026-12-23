import { describe, expect, it, vi } from 'vitest'
import { AccessBudgetExceededError } from './errors'
import { queryClient } from './queryClient'
import { registerReadStepUpHandler, requestReadStepUp } from './readStepUp'

describe('read step-up', () => {
  it('holds a refusal that arrives before the prompt mounts, then hands it over once', () => {
    registerReadStepUpHandler(null)
    const refusal = new AccessBudgetExceededError('hour', 40)
    requestReadStepUp(refusal)
    const handler = vi.fn()
    registerReadStepUpHandler(handler)
    expect(handler).toHaveBeenCalledExactlyOnceWith(refusal)
    registerReadStepUpHandler(null)
    registerReadStepUpHandler(handler)
    expect(handler).toHaveBeenCalledOnce()
    registerReadStepUpHandler(null)
  })

  it('asks for a check when a query is refused for the access budget, and not for other failures', async () => {
    const handler = vi.fn()
    registerReadStepUpHandler(handler)
    const refusal = new AccessBudgetExceededError('day', 200)
    await queryClient.fetchQuery({ queryKey: ['read-step-up', 'budget'], queryFn: () => Promise.reject(refusal), retry: false }).catch(() => undefined)
    await queryClient.fetchQuery({ queryKey: ['read-step-up', 'other'], queryFn: () => Promise.reject(new Error('down')), retry: false }).catch(() => undefined)
    expect(handler).toHaveBeenCalledExactlyOnceWith(refusal)
    registerReadStepUpHandler(null)
    queryClient.clear()
  })
})
