import { createElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'

/** What a hook returns on its first render; its callbacks keep working afterwards. */
export function hookOnce<T>(useIt: () => T, client = new QueryClient(), wrap: (children: ReactNode) => ReactNode = (children) => children): T {
  let result: { value: T } | null = null
  const Probe = () => {
    result = { value: useIt() }
    return null
  }
  renderToStaticMarkup(createElement(QueryClientProvider, { client }, wrap(createElement(Probe))))
  if (!result) throw new Error('The hook did not render')
  return (result as { value: T }).value
}

export const settled = () => new Promise((resolve) => setTimeout(resolve, 0))
