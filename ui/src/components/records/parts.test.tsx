import { Children, isValidElement, type ComponentProps, type ReactElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { Button } from '@/components/ui/Button'
import { LoadMore } from './parts'

const list = { hasNextPage: true, isFetching: false, isFetchingNextPage: false, isFetchNextPageError: false, fetchNextPage: () => undefined }

const buttonOf = (props: ComponentProps<typeof LoadMore>) => {
  const drawn = LoadMore(props) as ReactElement<{ children: ReactNode }>
  const button = Children.toArray(drawn.props.children).find((child) => isValidElement(child) && child.type === Button)
  return (button as ReactElement<ComponentProps<typeof Button>>).props
}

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
    const again = renderToStaticMarkup(<LoadMore list={{ ...list, isFetchNextPageError: true, isFetching: true, isFetchingNextPage: true }} what="entries" />)
    expect(again).toContain('Trying again…')
    expect(again).toContain('aria-disabled="true"')
  })

  it('asks for nothing while the rows on screen are read again, and keeps its words and the focus', () => {
    const fetchNextPage = vi.fn()
    const reloading = buttonOf({ list: { ...list, isFetching: true, fetchNextPage }, what: 'messages', label: 'Show earlier messages' })
    expect(reloading['aria-disabled']).toBe(true)
    expect(reloading.disabled).toBeUndefined()
    expect(reloading.children).toBe('Show earlier messages')
    reloading.onClick?.({} as never)
    expect(fetchNextPage).not.toHaveBeenCalled()
  })

  it.each([false, true])('asks for the next page otherwise, also after a failure: %s', (isFetchNextPageError) => {
    const fetchNextPage = vi.fn()
    const ready = buttonOf({ list: { ...list, isFetchNextPageError, fetchNextPage }, what: 'messages' })
    expect(ready['aria-disabled']).toBe(false)
    ready.onClick?.({} as never)
    expect(fetchNextPage).toHaveBeenCalledOnce()
  })
})
