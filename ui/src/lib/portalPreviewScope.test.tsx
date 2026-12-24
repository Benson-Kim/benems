import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { DutyScope } from './missionTypes'
import { usePortalGraduateState } from './portal'
import { setViewAs } from './session'
import { stubMemoryStorage } from './testStorage'

function Probe() {
  const { graduates, graduateId, canPreview } = usePortalGraduateState()
  return <output data-state={JSON.stringify({ ids: graduates.map((g) => g.id), graduateId, canPreview })} />
}

const stateOf = () => {
  const html = renderToStaticMarkup(
    <QueryClientProvider client={new QueryClient()}>
      <Probe />
    </QueryClientProvider>,
  )
  const raw = /data-state="([^"]*)"/.exec(html)?.[1] ?? ''
  return JSON.parse(raw.replace(/&quot;/g, '"')) as { ids: string[]; graduateId: string; canPreview: boolean }
}

const school = (schoolName: string): DutyScope[] => [{ kind: 'SCHOOL', schoolName }]

beforeEach(() => {
  stubMemoryStorage()
})

afterEach(() => {
  setViewAs(null)
})

describe('portal preview for a school-scoped coordinator', () => {
  it('lists only graduates of schools in scope and opens one of them', () => {
    // The first graduate in the seed is from Kaaga Girls, outside this scope
    setViewAs({ role: 'Scholarship coordinator', scope: school('Kaaga Boys') })
    const state = stateOf()
    expect(state.canPreview).toBe(true)
    expect(state.ids).toEqual(['KH-0391'])
    expect(state.graduateId).toBe('KH-0391')
  })

  it('lists every graduate for organization scope', () => {
    setViewAs({ role: 'Scholarship coordinator', scope: [{ kind: 'ORGANIZATION' }] })
    const state = stateOf()
    expect(state.ids.length).toBeGreaterThan(1)
    expect(state.graduateId).toBe(state.ids[0])
  })
})
