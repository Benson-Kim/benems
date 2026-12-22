import { afterEach, describe, expect, it, vi } from 'vitest'
import { onlineManager } from '@tanstack/react-query'
import { UserFacingError } from './errors'
import { queryClient } from './queryClient'
import { setViewAs } from './session'
import { ConflictError } from './storeTypes'

describe('queryClient defaults and session isolation', () => {
  afterEach(() => {
    onlineManager.setOnline(true)
    setViewAs(null)
    queryClient.clear()
  })

  it('runs queries and mutations even when browser reports offline (networkMode: always)', async () => {
    onlineManager.setOnline(false)

    const result = await queryClient.fetchQuery({
      queryKey: ['offline-query-test'],
      queryFn: async () => 'local-store-ok',
    })
    expect(result).toBe('local-store-ok')

    const mutation = queryClient.getMutationCache().build(queryClient, {
      mutationFn: async (value: string) => `saved:${value}`,
    })
    await expect(mutation.execute('draft')).resolves.toBe('saved:draft')
  })

  it('does not retry AbortError, ConflictError, or non-retryable UserFacingError', async () => {
    const cases = [
      new DOMException('Aborted', 'AbortError'),
      new ConflictError(null),
      new UserFacingError('Validation failed', { retryable: false }),
    ]

    for (const [idx, error] of cases.entries()) {
      const fn = vi.fn().mockRejectedValue(error)
      await expect(
        queryClient.fetchQuery({
          queryKey: ['no-retry-test', idx],
          queryFn: fn,
          retryDelay: 0,
        }),
      ).rejects.toThrow()
      expect(fn).toHaveBeenCalledTimes(1)
    }
  })

  it('retries retryable UserFacingError and generic transient errors once', async () => {
    const retryableFn = vi
      .fn()
      .mockRejectedValueOnce(new UserFacingError('Temporary outage', { retryable: true }))
      .mockResolvedValueOnce('recovered')

    await expect(
      queryClient.fetchQuery({
        queryKey: ['retryable-user-error'],
        queryFn: retryableFn,
        retryDelay: 0,
      }),
    ).resolves.toBe('recovered')
    expect(retryableFn).toHaveBeenCalledTimes(2)

    const transientFn = vi
      .fn()
      .mockRejectedValueOnce(new Error('Network blip'))
      .mockResolvedValueOnce('ok')

    await expect(
      queryClient.fetchQuery({
        queryKey: ['retryable-transient-error'],
        queryFn: transientFn,
        retryDelay: 0,
      }),
    ).resolves.toBe('ok')
    expect(transientFn).toHaveBeenCalledTimes(2)
  })

  it('clears both queryCache and mutationCache when the active session role changes or signOut calls clear()', async () => {
    queryClient.setQueryData(['beneficiaries', { page: 1 }], { items: ['A'], total: 1 })
    const mutation = queryClient.getMutationCache().build(queryClient, {
      mutationFn: async () => 'done',
    })
    await mutation.execute(undefined)
    expect(queryClient.getQueryCache().getAll()).toHaveLength(1)
    expect(queryClient.getMutationCache().getAll()).toHaveLength(1)

    setViewAs({ role: 'Records steward', scope: [{ kind: 'ORGANIZATION' }] })
    expect(queryClient.getQueryCache().getAll()).toHaveLength(0)
    expect(queryClient.getMutationCache().getAll()).toHaveLength(0)
  })

  it('prefix-invalidates root beneficiary query together with timeline, overview, and engagement sub-queries', async () => {
    queryClient.setQueryData(['beneficiary', 'BEN-1'], { id: 'BEN-1' })
    queryClient.setQueryData(['beneficiary', 'BEN-1', 'timeline'], [])
    queryClient.setQueryData(['beneficiary', 'BEN-1', 'overview'], {})
    queryClient.setQueryData(['beneficiary', 'BEN-1', 'engagement'], {})
    queryClient.setQueryData(['beneficiary', 'BEN-2'], { id: 'BEN-2' })

    await queryClient.invalidateQueries({ queryKey: ['beneficiary', 'BEN-1'] })

    expect(queryClient.getQueryState(['beneficiary', 'BEN-1'])?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(['beneficiary', 'BEN-1', 'timeline'])?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(['beneficiary', 'BEN-1', 'overview'])?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(['beneficiary', 'BEN-1', 'engagement'])?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(['beneficiary', 'BEN-2'])?.isInvalidated).toBe(false)
  })
})
