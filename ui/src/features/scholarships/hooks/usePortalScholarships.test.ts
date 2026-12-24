import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { UserFacingError } from '@/lib/errors'
import { stubMemoryStorage } from '@/lib/testStorage'
import { scholarshipKeys } from '../api/keys'
import { portalApi } from '../api/portalApi'
import type { PortalAccess, PortalApi, PortalPage, PortalReceipt } from '../api/types'
import { aPortalApplication } from '../testCases'
import { hookOnce, settled } from '../testHooks'
import { mineQuery, settlePortalWrite, usePortalMutations, type MinePages } from './usePortalScholarships'
import { useWrite, type Write } from './useWrite'

const page = (change: Partial<PortalPage> = {}): PortalPage => ({
  items: [aPortalApplication()],
  next_cursor: null,
  graduates: [{ id: 'graduate-1', name: 'Amani Test' }],
  open_cycles: [],
  is_preview: false,
  ...change,
})
const receipt: PortalReceipt = { id: 'application-1', reference_code: 'PSS-2026-TEST0001', state: 'SUBMITTED', current_revision: 1, version: 2 }

beforeEach(() => {
  stubMemoryStorage()
  authApi.clearStepUp()
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('reading the page', () => {
  it('passes on the signal that stops a read nobody is waiting for', async () => {
    const client = new QueryClient()
    let seen: AbortSignal | undefined
    const api = {
      listMine: (_id: string, _cursor: string | null, signal?: AbortSignal) => {
        seen = signal
        return new Promise<PortalPage>(() => undefined)
      },
    } as unknown as PortalApi
    void client.fetchInfiniteQuery(mineQuery(api, 'graduate-1')).catch(() => undefined)
    await settled()
    expect(seen?.aborted).toBe(false)
    await client.cancelQueries({ queryKey: scholarshipKeys.mine('graduate-1') })
    expect(seen?.aborted).toBe(true)
  })
})

describe('after a save', () => {
  it('drops a read that started before it, so the old state cannot come back', async () => {
    const client = new QueryClient()
    const queryKey = scholarshipKeys.mine('graduate-1')
    client.setQueryData<MinePages>(queryKey, { pages: [page()], pageParams: [null] })
    let answerLate: (value: PortalPage) => void = () => undefined
    const api = { listMine: () => new Promise<PortalPage>((resolve) => (answerLate = resolve)) } as unknown as PortalApi
    void client.fetchInfiniteQuery(mineQuery(api, 'graduate-1')).catch(() => undefined)
    await settled()

    await settlePortalWrite(client, 'graduate-1', receipt)
    answerLate(page())
    await settled()

    expect(client.getQueryData<MinePages>(queryKey)?.pages[0].items[0]).toMatchObject({ state: 'SUBMITTED', version: 2 })
    expect(client.getQueryState(queryKey)?.isInvalidated).toBe(true)
  })
})

describe('writing from the page', () => {
  const access = (isPreview: boolean): PortalAccess => ({ graduateId: 'graduate-1', isPreview })

  it('sends nothing for a previewer', async () => {
    const start = vi.spyOn(portalApi, 'start').mockResolvedValue(receipt)
    const move = vi.spyOn(portalApi, 'move').mockResolvedValue(receipt)
    const onSaved = vi.fn()
    const writes = hookOnce(() => usePortalMutations(access(true), 'graduate-1'))
    writes.start({ cycle_id: 'cycle-1', course_label: 'BSc' }, onSaved)
    writes.move(aPortalApplication(), { action: 'WITHDRAW', reason: 'Changed plans' }, onSaved)
    await settled()
    expect(start).not.toHaveBeenCalled()
    expect(move).not.toHaveBeenCalled()
    expect(onSaved).not.toHaveBeenCalled()
  })

  it('sends the version on screen for the owner', async () => {
    const move = vi.spyOn(portalApi, 'move').mockResolvedValue(receipt)
    const onSaved = vi.fn()
    hookOnce(() => usePortalMutations(access(false), 'graduate-1')).move(aPortalApplication({ version: 5 }), { action: 'SUBMIT' }, onSaved)
    await settled()
    expect(move).toHaveBeenCalledWith(access(false), 'application-1', { action: 'SUBMIT' }, { key: expect.any(String) as string, version: 5 })
    expect(onSaved).toHaveBeenCalledOnce()
  })
})

describe('one save per change', () => {
  const write = (send: Write<string>['send'], content: string, stepUp = false): Write<string> => ({
    intent: ['x', content],
    send,
    settle: async () => undefined,
    onStale: () => undefined,
    fallback: 'Failed.',
    stepUp,
  })

  it('reuses the key when the same change is retried, and never for a different one', async () => {
    const { save } = hookOnce(() => useWrite('test'))
    const send = vi.fn<(key: string) => Promise<string>>().mockRejectedValueOnce(new UserFacingError('Lost.')).mockResolvedValue('ok')
    for (const content of ['same', 'same', 'other', 'same']) {
      save(write(send, content))
      await settled()
    }
    const [lost, retried, other, again] = send.mock.calls.map(([key]) => key)
    expect(retried).toBe(lost)
    expect(other).not.toBe(lost)
    expect(again).not.toBe(lost)
  })

  it('ignores a second click while the first is still saving', async () => {
    const { save } = hookOnce(() => useWrite('test'))
    const send = vi.fn(() => new Promise<string>(() => undefined))
    save(write(send, 'same'))
    save(write(send, 'same'))
    await settled()
    expect(send).toHaveBeenCalledOnce()
  })

  it('sends a sensitive change only after a step-up check', async () => {
    const { save } = hookOnce(() => useWrite('test'))
    const send = vi.fn(async () => 'ok')
    save(write(send, 'decide', true))
    await settled()
    expect(send).not.toHaveBeenCalled()
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    save(write(send, 'decide', true))
    await settled()
    expect(send).toHaveBeenCalledOnce()
  })
})
