import { expect, it, vi } from 'vitest'
import { hookOnce, settled } from './records/testHooks'
import { answerTo, useAskedSearch } from './useAskedSearch'

it('shows an answer only for the text it was asked with', () => {
  const answer = { search: 'zawadi c', rows: ['Zawadi Child'], problem: null }
  expect(answerTo(answer, '  zawadi   c ')).toBe(answer)
  expect(answerTo(answer, 'zawadi')).toBeNull()
  expect(answerTo(answer, '')).toBeNull()
  expect(answerTo(null, 'zawadi')).toBeNull()
})

it('sends nothing while typing, and nothing the server would refuse', async () => {
  const send = vi.fn(async () => ['Zawadi'])
  const refused = hookOnce(() => useAskedSearch({ send, problemOf: () => 'Type at least 3 letters.', fallback: 'No.' }))
  refused.setSearch('zawadi')
  refused.find()
  await settled()
  expect(send).not.toHaveBeenCalled()
  const asked = hookOnce(() => useAskedSearch({ send, problemOf: () => null, fallback: 'No.' }))
  asked.find()
  asked.find()
  await settled()
  expect(send).toHaveBeenCalledTimes(1)
})
