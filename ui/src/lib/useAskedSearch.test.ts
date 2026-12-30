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

const searchFor = (send: (search: string) => Promise<string[]>, problem: string | null = null) =>
  hookOnce(() => {
    const search = useAskedSearch({ send, problemOf: () => problem, fallback: 'No.' })
    // Drawn again with the text in it, as after typing
    if (search.search === '') search.setSearch('zawadi')
    return search
  })

it('sends nothing that the server would refuse', async () => {
  const send = vi.fn(async () => ['Zawadi'])
  searchFor(send, 'Type at least 3 letters.').find()
  await settled()
  expect(send).not.toHaveBeenCalled()
})

it('sends a search once, however often it is asked for meanwhile', async () => {
  const send = vi.fn(async () => ['Zawadi'])
  const asked = searchFor(send)
  asked.find()
  asked.find()
  await settled()
  expect(send.mock.calls).toEqual([['zawadi']])
})
