import type { ComponentProps, ReactElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, expect, it, vi } from 'vitest'
import { Button } from './Button'
import { ServerUnreachable } from './ServerUnreachable'

const kept = vi.hoisted(() => ({ state: 'waiting', seen: [] as string[] }))
vi.mock('react', async (load) => ({
  ...(await load<typeof import('react')>()),
  useState: () => [
    kept.state,
    (next: string) => {
      kept.state = next
      kept.seen.push(next)
    },
  ],
}))

type Drawn = ReactElement<{ children: ReactElement<{ actions: ReactElement<ComponentProps<typeof Button>> }> }>
const press = (retry: () => Promise<unknown>) => {
  const { actions } = (ServerUnreachable({ retry }) as Drawn).props.children.props
  actions.props.onClick?.({} as never)
}

beforeEach(() => {
  kept.state = 'waiting'
  kept.seen = []
})

it('says that nobody is signed out by this and offers to try again', () => {
  const html = renderToStaticMarkup(<ServerUnreachable retry={() => Promise.resolve()} />)
  for (const words of ['The server cannot be reached', 'This does not sign you out', 'Try again']) expect(html).toContain(words)
})

it('says so each time there is still no answer', async () => {
  for (let time = 0; time < 2; time += 1) {
    press(() => Promise.resolve())
    await vi.waitFor(() => expect(kept.state).toBe('failedAgain'))
    expect(renderToStaticMarkup(<ServerUnreachable retry={() => Promise.resolve()} />)).toContain('<span role="alert">There is still no answer.')
  }
  expect(kept.seen).toEqual(['trying', 'failedAgain', 'trying', 'failedAgain'])
})

it('asks once at a time', () => {
  const retry = vi.fn(() => new Promise(() => undefined))
  press(retry)
  press(retry)
  expect(retry).toHaveBeenCalledOnce()
})
