import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Calendar } from './Calendar'
import { TimeField } from './TimeField'

describe('a time of day', () => {
  it.each(['00:05', '12:00', '18:30'])('shows %s on the 24-hour clock', (value) => {
    const html = renderToStaticMarkup(<TimeField value={value} onChange={() => undefined} />)
    expect(html).toContain(value)
    expect(html).not.toMatch(/\b[AP]M\b/i)
  })
})

describe('the month a calendar opens on', () => {
  beforeEach(() => void vi.useFakeTimers({ now: new Date('2026-05-04T09:00:00Z') }))
  afterEach(() => void vi.useRealTimers())
  const month = (props: { start?: string; min?: string; max?: string }) => renderToStaticMarkup(<Calendar start="" onPick={() => undefined} {...props} />)

  it.each([
    ['that of the chosen date', { start: '2011-08-20' }, 'August 2011'],
    ['today’s', {}, 'May 2026'],
    ['the first that may be chosen', { min: '2027-01-15' }, 'January 2027'],
    ['the last that may be chosen', { max: '2025-11-30' }, 'November 2025'],
  ])('is %s', (_, props, words) => {
    expect(month(props)).toContain(words)
  })
})
