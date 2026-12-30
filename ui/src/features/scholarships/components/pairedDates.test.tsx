import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, expect, it, vi } from 'vitest'
import { stubMemoryStorage } from '@/lib/testStorage'
import { aCase, anAward } from '../testCases'
import { CreateAwardForm, EditTermsForm } from './AwardLifecycleSection'
import { CycleForm } from './CycleManagementPanel'

interface DateProps {
  label: string
  value: string
  onChange: (iso: string) => void
}

const page = vi.hoisted(() => ({ state: [] as unknown[], next: 0, dates: new Map<string, DateProps>() }))

// A form is drawn to text here, which forgets its state. This keeps it, and shows a change only when drawn again.
vi.mock('react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('react')>()),
  useState: (initial: unknown) => {
    const at = page.next++
    if (!(at in page.state)) page.state[at] = typeof initial === 'function' ? initial() : initial
    const set = (change: unknown) => {
      page.state[at] = typeof change === 'function' ? change(page.state[at]) : change
    }
    return [page.state[at], set]
  },
}))
vi.mock('@/components/ui/DateField', () => ({
  DateField: (props: DateProps) => {
    page.dates.set(props.label, props)
    return null
  },
}))

beforeEach(() => {
  stubMemoryStorage()
  page.state = []
})

const detail = aCase({ award: anAward() }, { can_manage: true })
const done = () => undefined

it.each([
  ['a cycle', <CycleForm key="cycle" cycle={null} onDone={done} />, 'Opens on', 'Closes on'],
  ['a new award', <CreateAwardForm key="new" detail={detail} />, 'Starts on', 'Ends on'],
  ['an award', <EditTermsForm key="edit" detail={detail} award={anAward()} onDone={done} />, 'Starts on', 'Ends on'],
])('two dates of %s changed at the same moment are both kept', (_, form, first, last) => {
  const draw = () => {
    page.next = 0
    page.dates.clear()
    renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{form}</QueryClientProvider>)
    return { first: page.dates.get(first)!, last: page.dates.get(last)! }
  }
  const drawn = draw()
  drawn.last.onChange('2027-01-01')
  drawn.first.onChange('2027-02-01')
  const after = draw()
  expect([after.first.value, after.last.value]).toEqual(['2027-02-01', '2027-01-01'])
})
