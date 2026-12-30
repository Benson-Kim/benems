import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import { LoadMore } from './parts'

const list = { hasNextPage: true, isFetchingNextPage: false, isFetchNextPageError: false, fetchNextPage: () => undefined }

describe('LoadMore', () => {
  it('offers more only while there is more', () => {
    expect(renderToStaticMarkup(<LoadMore list={list} what="entries" />)).toContain('Show more entries')
    expect(renderToStaticMarkup(<LoadMore list={{ ...list, hasNextPage: false }} what="entries" />)).toBe('')
    expect(renderToStaticMarkup(<LoadMore list={list} what="messages" label="Show earlier messages" />)).toContain('Show earlier messages')
  })

  it('says that the next page failed and lets the person ask for it again', () => {
    const failed = renderToStaticMarkup(<LoadMore list={{ ...list, isFetchNextPageError: true }} what="entries" />)
    expect(failed).toMatch(/role="alert"[^>]*>More entries could not be loaded\./)
    expect(failed).toContain('Try again')
    const again = renderToStaticMarkup(<LoadMore list={{ ...list, isFetchNextPageError: true, isFetchingNextPage: true }} what="entries" />)
    expect(again).toContain('Trying again…')
    expect(again).toContain('disabled')
  })
})
