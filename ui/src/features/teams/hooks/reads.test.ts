import { createElement } from 'react'
import { QueryClient } from '@tanstack/react-query'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { signedInUser } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { teamsKeys } from '../api/keys'
import { hookOnce } from '@/lib/records/testHooks'
import { aDuty, aMember, aTask } from '../testRecords'
import { useMemberChoices } from './useChoices'
import { useDuty } from './useDuties'
import { useTaskDetail } from './useTaskDetail'
import { useTasks } from './useTasks'
import { useTeamMember } from './useTeamMembers'

const inPage = (link: string) => (children: React.ReactNode) => createElement(MemoryRouter, { initialEntries: [link] }, children)

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('reads', () => {
  it('leave the team list alone until somebody goes to choose from it', () => {
    const client = new QueryClient()
    expect(hookOnce(useMemberChoices, client)).toMatchObject({ members: [], isLoading: false })
    const { queryKey } = client.getQueryCache().getAll()[0]
    expect(client.getQueryState(queryKey)?.fetchStatus).toBe('idle')
  })

  it('take the filters from the link', () => {
    const { filters, list } = hookOnce(useTasks, undefined, inPage('/team?view=tasks&show=OVERDUE&mine=1'))
    expect(filters).toMatchObject({ show: 'OVERDUE', mine: true })
    expect(list.fetchStatus).toBe('fetching')
  })

  it('check an opened record again, even over a copy from a moment ago', () => {
    const keys = teamsKeys(signedInUser.sessionEpoch)
    const client = new QueryClient({ defaultOptions: { queries: { staleTime: 60_000 } } })
    client.setQueryData(keys.member('member-1'), aMember())
    client.setQueryData(keys.duty('duty-1'), aDuty())
    client.setQueryData(keys.task('task-1'), aTask())
    expect(hookOnce(() => useTeamMember(aMember()), client).isStale).toBe(true)
    expect(hookOnce(() => useDuty(aDuty()), client).isStale).toBe(true)
    expect(hookOnce(() => useTaskDetail(aTask()), client).detail.isStale).toBe(true)
  })
})
