import { expect, it, vi } from 'vitest'
import { ErrorNote } from './parts'

const effects: (() => unknown)[] = []
const scrollIntoView = vi.hoisted(() => vi.fn(async () => undefined))

vi.mock('react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react')>()),
  useRef: () => ({ current: { scrollIntoView } }),
  useEffect: (effect: () => unknown) => void effects.push(effect),
}))

it('brings a refusal into view and leaves nothing to clean up, also where scrolling answers with a promise', () => {
  ErrorNote({ message: 'Refused.' })
  expect(effects).toHaveLength(1)
  expect(effects[0]()).toBeUndefined()
  expect(scrollIntoView).toHaveBeenCalledOnce()
})
