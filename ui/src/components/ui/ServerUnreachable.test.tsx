import { renderToStaticMarkup } from 'react-dom/server'
import { expect, it } from 'vitest'
import { ServerUnreachable } from './ServerUnreachable'

it('says that nobody is signed out by this and offers to try again', () => {
  const html = renderToStaticMarkup(<ServerUnreachable retry={() => Promise.resolve()} />)
  expect(html).toContain('role="alert"')
  for (const words of ['The server cannot be reached', 'This does not sign you out', 'Try again']) expect(html).toContain(words)
})
