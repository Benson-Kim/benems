import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { OutdatedRecordError, SlowDownError, UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/storeTypes'
import type { Answers, OwnSurvey } from '../api/types'
import { anOwnSurvey } from '../testRecords'
import { Autosave, SAVE_EVERY_MS, SPREAD_MS, type SaveState } from './autosave'

const offline = () => new UserFacingError('Could not reach the server.', { retryable: true })
const LONGEST = SAVE_EVERY_MS + SPREAD_MS

function desk({ random = 0 } = {}) {
  vi.spyOn(Math, 'random').mockReturnValue(random)
  const server = { version: 1, answers: {} as Answers, status: 'assigned' as OwnSurvey['status'] }
  const survey = () => anOwnSurvey({ ...server })
  const keep = async (answers: Answers, version: number) => {
    if (version !== server.version) throw new ConflictError(null)
    Object.assign(server, { version: version + 1, answers })
    return survey()
  }
  const save = vi.fn(keep)
  const load = vi.fn(async () => survey())
  const states: SaveState[] = []
  const autosave = new Autosave(survey(), { save, load }, (state) => states.push(state))
  return { autosave, save, load, keep, server, last: () => states.at(-1) }
}

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('saving from time to time', () => {
  it('waits half a minute at least, then saves only the latest answers', async () => {
    const { autosave, save, last } = desk()
    autosave.edit({ name: 'A' })
    await vi.advanceTimersByTimeAsync(10_000)
    autosave.edit({ name: 'Am' })
    expect(last()).toEqual({ kind: 'unsaved' })
    await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS - 10_001)
    expect(save).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(save.mock.calls).toEqual([[{ name: 'Am' }, 1]])
    expect(last()).toEqual({ kind: 'saved' })
  })

  it('spreads the saves of a class over a quarter of a minute more', async () => {
    const { autosave, save } = desk({ random: 0.999 })
    autosave.edit({ name: 'A' })
    await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS + SPREAD_MS / 2)
    expect(save).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(SPREAD_MS / 2)
    expect(save).toHaveBeenCalledOnce()
  })

  it('saves somebody who never stops typing, and never more than twice a minute', async () => {
    const { autosave, save } = desk()
    for (let second = 0; second < 120; second += 1) {
      autosave.edit({ name: String(second) })
      await vi.advanceTimersByTimeAsync(1000)
    }
    expect(save.mock.calls.length).toBeGreaterThanOrEqual(3)
    expect(save.mock.calls.length).toBeLessThanOrEqual(4)
  })

  it('sends nothing when the answers are back to what was saved', async () => {
    const { autosave, save, last } = desk()
    autosave.edit({ name: 'A' })
    autosave.edit({ name: '' })
    await vi.advanceTimersByTimeAsync(LONGEST)
    expect(save).not.toHaveBeenCalled()
    expect(last()).toEqual({ kind: 'saved' })
  })
})

describe('when the connection drops', () => {
  it('says so, tries less and less often, and saves once it is back', async () => {
    const { autosave, save, server, last } = desk()
    save.mockRejectedValue(offline())
    autosave.edit({ name: 'A' })
    await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS)
    expect(last()).toEqual({ kind: 'offline' })
    await vi.advanceTimersByTimeAsync(10 * 60_000)
    expect(save.mock.calls.length).toBeLessThanOrEqual(6)
    save.mockRestore()
    autosave.reconnected()
    await vi.advanceTimersByTimeAsync(SPREAD_MS)
    expect(server.answers).toEqual({ name: 'A' })
    expect(last()).toEqual({ kind: 'saved' })
  })

  it('takes a save whose answer was lost for its own, not for somebody else’s', async () => {
    const { autosave, save, keep, last } = desk()
    save.mockImplementationOnce(async (answers, version) => {
      await keep(answers, version)
      throw offline()
    })
    autosave.edit({ name: 'A' })
    await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS)
    autosave.edit({ name: 'Ab' })
    await vi.advanceTimersByTimeAsync(3 * LONGEST)
    expect(last()).toEqual({ kind: 'saved' })
    expect(save.mock.lastCall).toEqual([{ name: 'Ab' }, 2])
  })
})

it('leaves the server alone for as long as it asks', async () => {
  const { autosave, save, last } = desk()
  save.mockRejectedValueOnce(new SlowDownError('Slow down.', 120, 'rate_limited'))
  autosave.edit({ name: 'A' })
  await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS)
  expect(last()).toEqual({ kind: 'waiting' })
  autosave.edit({ name: 'Ab' })
  autosave.reconnected()
  await autosave.flush()
  await vi.advanceTimersByTimeAsync(119_000)
  expect(save).toHaveBeenCalledOnce()
  await vi.advanceTimersByTimeAsync(1000)
  expect(save).toHaveBeenCalledTimes(2)
})

describe('answers given in two places', () => {
  const conflicted = async () => {
    const given = desk()
    Object.assign(given.server, { version: 5, answers: { name: 'Theirs' } })
    given.autosave.edit({ name: 'Mine' })
    await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS)
    expect(given.last()).toMatchObject({ kind: 'elsewhere' })
    return given
  }

  it('overwrites nothing until the person chooses', async () => {
    const { autosave, save, server } = await conflicted()
    autosave.edit({ name: 'Mine still' })
    await vi.advanceTimersByTimeAsync(5 * LONGEST)
    expect(save).toHaveBeenCalledOnce()
    expect(server.answers).toEqual({ name: 'Theirs' })
  })

  it('keeps the answers chosen', async () => {
    const { autosave, server } = await conflicted()
    expect(autosave.settle('mine')).toEqual({ name: 'Mine' })
    await vi.advanceTimersByTimeAsync(LONGEST)
    expect(server.answers).toEqual({ name: 'Mine' })
    const other = await conflicted()
    expect(other.autosave.settle('theirs')).toEqual({ name: 'Theirs' })
    expect(other.last()).toEqual({ kind: 'saved' })
  })
})

describe('the end of a survey', () => {
  it('stops saving once it has closed', async () => {
    const { autosave, save, last } = desk()
    save.mockRejectedValue(new OutdatedRecordError('This survey has closed, so it takes no more answers.'))
    autosave.edit({ name: 'A' })
    await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS)
    autosave.edit({ name: 'Ab' })
    await vi.advanceTimersByTimeAsync(10 * LONGEST)
    expect(save).toHaveBeenCalledOnce()
    expect(last()).toMatchObject({ kind: 'closed' })
  })

  it('sends with the version of the save that was still on its way, and saves nothing afterwards', async () => {
    const { autosave, save, keep } = desk()
    save.mockImplementationOnce(async (answers, version) => {
      await new Promise((resolve) => setTimeout(resolve, 5000))
      return keep(answers, version)
    })
    autosave.edit({ name: 'A' })
    await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS)
    autosave.edit({ name: 'Ab' })
    const send = vi.fn(async (version: number) => anOwnSurvey({ version: version + 1, status: 'completed' }))
    const sending = autosave.submit(send)
    await vi.advanceTimersByTimeAsync(10 * LONGEST)
    await sending
    expect(send).toHaveBeenCalledExactlyOnceWith(2)
    expect(save).toHaveBeenCalledOnce()
  })

  it('sends after the save that waited behind the one on its way, with its version', async () => {
    const { autosave, save, keep } = desk()
    save.mockImplementation(async (answers, version) => {
      await new Promise((resolve) => setTimeout(resolve, 5000))
      return keep(answers, version)
    })
    autosave.edit({ name: 'A' })
    await vi.advanceTimersByTimeAsync(SAVE_EVERY_MS)
    autosave.edit({ name: 'Ab' })
    void autosave.flush()
    const send = vi.fn(async (version: number) => anOwnSurvey({ version: version + 1, status: 'completed' }))
    const sending = autosave.submit(send)
    await vi.advanceTimersByTimeAsync(10 * LONGEST)
    await sending
    expect(save.mock.calls).toEqual([
      [{ name: 'A' }, 1],
      [{ name: 'Ab' }, 2],
    ])
    expect(send).toHaveBeenCalledExactlyOnceWith(3)
  })

  it('sends after a save that starts in the same moment, with its version', async () => {
    const { autosave } = desk()
    autosave.edit({ name: 'A' })
    void autosave.flush()
    const send = vi.fn(async (version: number) => anOwnSurvey({ version: version + 1, status: 'completed' }))
    await autosave.submit(send)
    expect(send).toHaveBeenCalledExactlyOnceWith(2)
  })

  it('saves nothing beside the answers being sent when the connection comes back', async () => {
    const { autosave, save } = desk()
    save.mockRejectedValueOnce(offline())
    autosave.edit({ name: 'A' })
    await autosave.flush()
    const sending = autosave.submit(async (version) => {
      await new Promise((resolve) => setTimeout(resolve, 5000))
      return anOwnSurvey({ version: version + 1, status: 'completed' })
    })
    autosave.reconnected()
    await vi.advanceTimersByTimeAsync(10 * LONGEST)
    await sending
    expect(save).toHaveBeenCalledOnce()
  })

  it.each([
    ['leaving', 'leave'],
    ['saving now', 'flush'],
  ] as const)('%s during a send waits for it, and saves only what is still unsaved', async (_, way) => {
    for (const isRefused of [true, false]) {
      const { autosave, save, server } = desk()
      save.mockRejectedValueOnce(offline())
      autosave.edit({ name: 'A' })
      await autosave.flush()
      const sending = autosave.submit(async (version) => {
        await new Promise((resolve) => setTimeout(resolve, 5000))
        if (isRefused) throw offline()
        return anOwnSurvey({ version: version + 1, status: 'completed' })
      })
      const ended = expect(sending)[isRefused ? 'rejects' : 'resolves'].toBeDefined()
      await vi.advanceTimersByTimeAsync(1000)
      void autosave[way]()
      await vi.advanceTimersByTimeAsync(3000)
      expect(save).toHaveBeenCalledOnce()
      await vi.advanceTimersByTimeAsync(1000)
      await ended
      expect(save).toHaveBeenCalledTimes(isRefused ? 2 : 1)
      expect(server.answers).toEqual(isRefused ? { name: 'A' } : {})
    }
  })

  it.each([
    ['the connection is gone', offline()],
    ['the server asks for a pause', new SlowDownError('Try again later.', null, null)],
  ])('does not call saved answers unsaved when sending fails because %s', async (_, failure) => {
    const { autosave, last } = desk()
    autosave.edit({ name: 'A' })
    await autosave.flush()
    await expect(autosave.submit(() => Promise.reject(failure))).rejects.toBe(failure)
    expect(last()).toEqual({ kind: 'saved' })
  })

  it('says what stops the answers that are still unsaved after a failed send, and that a survey has closed', async () => {
    const { autosave, last } = desk()
    autosave.edit({ name: 'A' })
    await expect(autosave.submit(() => Promise.reject(offline()))).rejects.toThrow()
    expect(last()).toEqual({ kind: 'offline' })
    await autosave.flush()
    await expect(autosave.submit(() => Promise.reject(new OutdatedRecordError('This survey has closed.')))).rejects.toThrow()
    expect(last()).toEqual({ kind: 'closed', message: 'This survey has closed.' })
  })

  it('keeps saving when sending failed', async () => {
    const { autosave, server } = desk()
    autosave.edit({ name: 'A' })
    await expect(autosave.submit(() => Promise.reject(offline()))).rejects.toThrow('Could not reach')
    await vi.advanceTimersByTimeAsync(LONGEST)
    expect(server.answers).toEqual({ name: 'A' })
  })

  it('sends what is left on the way out, and nothing more after that', async () => {
    const { autosave, save } = desk()
    save.mockRejectedValue(offline())
    autosave.edit({ name: 'A' })
    autosave.leave()
    await vi.advanceTimersByTimeAsync(10 * LONGEST)
    expect(save).toHaveBeenCalledOnce()
  })
})
