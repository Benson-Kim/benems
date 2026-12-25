import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { UserFacingError } from '@/lib/errors'
import { signedInUser } from '@/lib/session'
import { ConflictError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { teamsKeys } from '../api/keys'
import { teamsApi } from '../api/teamsApi'
import type { TeamsApi } from '../api/types'
import { hookOnce, settled } from '@/lib/records/testHooks'
import { aDuty, aMember, aTask } from '../testRecords'
import { useDutyMutations } from './useDutyMutations'
import { useTaskMutations } from './useTaskMutations'
import { useTeamMemberMutations } from './useTeamMemberMutations'

const member = aMember()
const duty = aDuty()
const task = aTask()
const answer = (method: keyof TeamsApi, value: unknown) => vi.spyOn(teamsApi, method as 'getTask').mockResolvedValue(value as never)
const optionsOf = (spy: ReturnType<typeof answer>, call = 0) => (spy.mock.calls[call] as unknown[]).at(-1) as { key: string; version?: number }
const members = (client?: QueryClient) => hookOnce(useTeamMemberMutations, client)
const duties = (client?: QueryClient) => hookOnce(useDutyMutations, client)
const tasks = (client?: QueryClient) => hookOnce(useTaskMutations, client)

beforeEach(() => {
  stubMemoryStorage()
  authApi.clearStepUp()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('each change names the version of the record it changes', () => {
  const cases: [keyof TeamsApi, () => void, number, unknown][] = [
    ['updateMember', () => members().update(member, { county: 'Meru' }), 4, member],
    ['archiveMember', () => members().archive(member, 'Moved'), 4, member],
    ['restoreMember', () => members().restore(member), 4, member],
    ['updateDuty', () => duties().update(duty, { until_date: null }), 5, duty],
    ['handOverDuty', () => duties().handOver(duty, { to_member_id: 'm2', until_date: '2026-12-31' }), 5, { handed_over: duty, next_duty: duty }],
    ['updateTask', () => tasks().update(task, { title: 'New' }), 6, task],
    ['moveTask', () => tasks().move(task, { command: 'COMPLETE', reason: '' }), 6, task],
    ['archiveTask', () => tasks().archive(task, 'Done with'), 6, task],
    ['restoreTask', () => tasks().restore(task), 6, task],
  ]
  it.each(cases)('%s', async (method, send, version, saved) => {
    const spy = answer(method, saved)
    send()
    await settled()
    expect(optionsOf(spy)).toEqual({ key: expect.any(String) as string, version })
  })
})

describe('changes that wait for a step-up check', () => {
  type Writes = ReturnType<typeof members>
  const cases: [keyof TeamsApi, (w: Writes) => void][] = [
    ['linkAccount', (w) => w.linkAccount(member, 'USR-099')],
    ['unlinkAccount', (w) => w.unlinkAccount(member)],
    ['deleteMember', (w) => w.remove(member)],
  ]
  it.each(cases)('%s', async (method, send) => {
    const spy = answer(method, member)
    const w = members()
    send(w)
    await settled()
    expect(spy).not.toHaveBeenCalled()
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    send(w)
    await settled()
    expect(spy).toHaveBeenCalledOnce()
    expect(optionsOf(spy).version).toBe(member.version)
  })
})

describe('the key a change is sent with', () => {
  it('stays the same for a retry, and is new for a different change', async () => {
    const spy = vi.spyOn(teamsApi, 'moveTask').mockRejectedValue(new Error('offline'))
    const w = tasks()
    w.move(task, { command: 'BLOCK', reason: 'Waiting' })
    await settled()
    w.move(task, { command: 'BLOCK', reason: 'Waiting' })
    await settled()
    w.move(task, { command: 'BLOCK', reason: 'Hall closed' })
    await settled()
    const [first, retry, other] = [0, 1, 2].map((call) => optionsOf(spy as never, call).key)
    expect(retry).toBe(first)
    expect(other).not.toBe(first)
  })

  it('goes out once for a double click', async () => {
    const spy = answer('createTask', task)
    const w = tasks()
    const input = { title: 'T', description: '', owner_id: 'm', collaborator_ids: [], event_id: null, session_id: null, due_date: null, required_for_event: false }
    w.create(input)
    w.create(input)
    await settled()
    expect(spy).toHaveBeenCalledOnce()
  })
})

describe('what is on screen afterwards', () => {
  const keys = teamsKeys(signedInUser.sessionEpoch)
  const loaded = () => {
    const client = new QueryClient()
    client.setQueryData(keys.task(task.id), task)
    client.setQueryData(keys.summary, {})
    client.setQueryData(['tasks', 'list'], [])
    return client
  }

  it('stops reads on their way before it shows what was saved, then reads the lists again', async () => {
    const saved = aTask({ version: 7, state: 'DONE' })
    answer('moveTask', saved)
    const client = loaded()
    const order: string[] = []
    const cancel = client.cancelQueries.bind(client)
    vi.spyOn(client, 'cancelQueries').mockImplementation(async (filters) => {
      await cancel(filters)
      order.push('cancelled')
    })
    const set = client.setQueryData.bind(client)
    vi.spyOn(client, 'setQueryData').mockImplementation((key, value) => {
      order.push('shown')
      return set(key, value as never)
    })
    const onSaved = vi.fn()
    tasks(client).move(task, { command: 'COMPLETE', reason: '' }, onSaved)
    await settled()
    expect(order).toEqual(['cancelled', 'shown'])
    expect(client.getQueryData(keys.task(task.id))).toEqual(saved)
    expect(client.getQueryState(keys.summary)?.isInvalidated).toBe(true)
    expect(client.getQueryState(['tasks', 'list'])?.isInvalidated).toBe(true)
    expect(onSaved).toHaveBeenCalledWith(saved)
  })

  it('reads the record again after a conflict, and never says it was saved', async () => {
    vi.spyOn(teamsApi, 'updateTask').mockRejectedValue(new ConflictError(null))
    const client = loaded()
    const onSaved = vi.fn()
    tasks(client).update(task, { title: 'New' }, onSaved)
    await settled()
    expect(onSaved).not.toHaveBeenCalled()
    expect(client.getQueryState(keys.task(task.id))?.isInvalidated).toBe(true)
  })

  it('keeps the record as it is when a rule refuses the change', async () => {
    vi.spyOn(teamsApi, 'updateTask').mockRejectedValue(new UserFacingError('This task is closed.', { code: 'task_closed' }))
    const client = loaded()
    tasks(client).update(task, { title: 'New' })
    await settled()
    expect(client.getQueryState(keys.task(task.id))?.isInvalidated).toBe(false)
  })

  it('forgets a deleted member', async () => {
    await authApi.verifyStepUp({ kind: 'totp', code: '123456' })
    answer('deleteMember', undefined)
    const client = new QueryClient()
    client.setQueryData(keys.member(member.id), member)
    members(client).remove(member)
    await settled()
    expect(client.getQueryData(keys.member(member.id))).toBeUndefined()
  })
})
