import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { authApi } from '@/lib/authApi'
import { UserFacingError } from '@/lib/errors'
import * as fileSave from '@/lib/fileSave'
import { hookOnce, settled } from '@/lib/records/testHooks'
import { signedInUser } from '@/lib/session'
import { ConflictError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { missionsKeys } from '../api/keys'
import { missionsApi } from '../api/missionsApi'
import type { MissionsApi } from '../api/types'
import { aBooking, aCount, aDay, aMission, anEvent, anItem, aPack, aSession, aVisit } from '../testRecords'
import { useLogisticsMutations, useParticipantMutations, useVolunteerMutations } from './useEventPartMutations'
import { useEventMutations } from './useEventMutations'
import { useMissionMutations } from './useMissionMutations'
import { usePackMutations } from './usePackMutations'
import { useRetreatMutations } from './useRetreatMutations'

const answer = (method: keyof MissionsApi, value: unknown) => vi.spyOn(missionsApi, method as 'getEvent').mockResolvedValue(value as never)
const optionsOf = (spy: ReturnType<typeof answer>, call = 0) => (spy.mock.calls[call] as unknown[]).at(-1) as { key: string; version?: number }
const events = (client?: QueryClient) => hookOnce(useEventMutations, client)
const missions = (client?: QueryClient) => hookOnce(useMissionMutations, client)
const retreats = () => hookOnce(useRetreatMutations)
const volunteers = (client?: QueryClient) => hookOnce(useVolunteerMutations, client)
const packs = () => hookOnce(usePackMutations)
const checked = () => authApi.verifyStepUp({ kind: 'totp', code: '123456' })

const event = anEvent()
const trip = aMission()
const booking = aBooking()

beforeEach(() => {
  stubMemoryStorage()
  authApi.clearStepUp()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('each change names the version of the record it changes', () => {
  const person = { id: 'person-1', event_id: 'event-1', version: 8 }
  const cases: [keyof MissionsApi, () => void, number, unknown][] = [
    ['updateEvent', () => events().update(event, { title: 'New' }), 3, event],
    ['moveEvent', () => events().move(event, 'PLAN'), 3, event],
    ['archiveEvent', () => events().archive(event, 'Over'), 3, event],
    ['restoreEvent', () => events().restore(event), 3, event],
    ['updateMission', () => missions().update(trip, { title: 'New' }), 7, trip],
    ['reschedule', () => missions().reschedule(trip, { shift_days: 1 }), 7, trip],
    ['createRetreat', () => missions().createRetreat(trip, { title: 'R', first_date: null, venue: '', owner_id: null }), 7, event],
    ['updateVisit', () => missions().updateVisit(aVisit(), { planned_count: 3 }), 2, aVisit()],
    ['updateDay', () => retreats().updateDay(aDay(2), { venue: 'New' }), 2, aDay(2)],
    ['updateSession', () => retreats().updateSession(aSession(), { title: 'New' }), 5, aSession()],
    ['updateCount', () => retreats().updateCount(aCount(), { actual_count: 38 }), 2, aCount()],
    ['updateLogistics', () => hookOnce(useLogisticsMutations).update(anItem(), { confirmed_quantity: 2 }), 2, anItem()],
    ['updateParticipant', () => hookOnce(useParticipantMutations).update(person, { rsvp: 'CONFIRMED' }), 8, person],
    ['confirmVolunteer', () => volunteers().confirm(booking), 6, booking],
    ['releaseVolunteer', () => volunteers().release(booking), 6, booking],
  ]
  it.each(cases)('%s', async (method, send, version, saved) => {
    const spy = answer(method, saved)
    send()
    await settled()
    expect(optionsOf(spy)).toEqual({ key: expect.any(String) as string, version })
  })
})

describe('changes that wait for a step-up check', () => {
  it('a decision about a plan, which names the plan that was read', async () => {
    const spy = answer('decidePlan', {})
    const { decide } = missions()
    decide(trip, 'SAFEGUARDING', 'APPROVED')
    await settled()
    expect(spy).not.toHaveBeenCalled()
    await checked()
    decide(trip, 'SAFEGUARDING', 'APPROVED')
    await settled()
    expect(spy).toHaveBeenCalledOnce()
    expect(optionsOf(spy).version).toBe(trip.version)
  })

  it('preparing and downloading an operations pack', async () => {
    const prepare = answer('preparePack', aPack())
    const download = answer('downloadPack', new Blob(['x']))
    const save = vi.spyOn(fileSave, 'triggerDownload').mockImplementation(() => undefined)
    const w = packs()
    w.prepare('mission-1', 'For the drivers')
    w.download(aPack(), 'MT-2028')
    await settled()
    expect(prepare).not.toHaveBeenCalled()
    expect(download).not.toHaveBeenCalled()
    await checked()
    packs().prepare('mission-1', 'For the drivers')
    packs().download(aPack(), 'MT-2028')
    await settled()
    expect(prepare).toHaveBeenCalledOnce()
    expect(save).toHaveBeenCalledWith('MT-2028-operations-pack.csv', expect.any(Blob))
  })
})

describe('the key a change is sent with', () => {
  it('stays the same for a retry, and is new for a different change', async () => {
    const spy = vi.spyOn(missionsApi, 'reschedule').mockRejectedValue(new Error('offline'))
    const w = missions()
    w.reschedule(trip, { shift_days: 1 })
    await settled()
    w.reschedule(trip, { shift_days: 1 })
    await settled()
    w.reschedule(trip, { shift_days: 2 })
    await settled()
    const [first, retry, other] = [0, 1, 2].map((call) => optionsOf(spy as never, call).key)
    expect(retry).toBe(first)
    expect(other).not.toBe(first)
  })

  it('goes out once for a double click', async () => {
    const spy = answer('confirmVolunteer', booking)
    const w = volunteers()
    w.confirm(booking)
    w.confirm(booking)
    await settled()
    expect(spy).toHaveBeenCalledOnce()
  })
})

describe('what is on screen afterwards', () => {
  const keys = missionsKeys(signedInUser.sessionEpoch)
  const loaded = () => {
    const client = new QueryClient()
    client.setQueryData(keys.mission(trip.id), trip)
    client.setQueryData(keys.days('retreat-1'), { items: [aDay()] })
    client.setQueryData(['tasks', 'list'], [])
    return client
  }

  it('is the whole programme read again, because any part of it can change the plan', async () => {
    answer('confirmVolunteer', booking)
    const client = loaded()
    volunteers(client).confirm(booking)
    await settled()
    expect(client.getQueryState(keys.mission(trip.id))?.isInvalidated).toBe(true)
    expect(client.getQueryState(keys.days('retreat-1'))?.isInvalidated).toBe(true)
    expect(client.getQueryState(['tasks', 'list'])?.isInvalidated).toBe(true)
  })

  it('shows what was saved at once', async () => {
    const saved = aMission({ version: 8, programme_revision: 5 })
    answer('reschedule', saved)
    const client = loaded()
    const onSaved = vi.fn()
    missions(client).reschedule(trip, { shift_days: 1 }, onSaved)
    await settled()
    expect(client.getQueryData(keys.mission(trip.id))).toEqual(saved)
    expect(onSaved).toHaveBeenCalledWith(saved)
  })

  it('is read again after a conflict, and never says it was saved', async () => {
    vi.spyOn(missionsApi, 'reschedule').mockRejectedValue(new ConflictError(null))
    const client = loaded()
    const onSaved = vi.fn()
    missions(client).reschedule(trip, { shift_days: 1 }, onSaved)
    await settled()
    expect(onSaved).not.toHaveBeenCalled()
    expect(client.getQueryState(keys.mission(trip.id))?.isInvalidated).toBe(true)
  })

  it('stays as it is when a rule refuses the change', async () => {
    vi.spyOn(missionsApi, 'confirmVolunteer').mockRejectedValue(new UserFacingError('They are not free at that time.', { code: 'resource_conflict' }))
    const client = loaded()
    const onSaved = vi.fn()
    volunteers(client).confirm(booking, onSaved)
    await settled()
    expect(onSaved).not.toHaveBeenCalled()
    expect(client.getQueryState(keys.mission(trip.id))?.isInvalidated).toBe(false)
  })
})
