import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Children, isValidElement, type ReactElement, type ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider, type QueryKey } from '@tanstack/react-query'
import { UserFacingError } from '@/lib/errors'
import { ReasonModal } from './RecordActions'
import { useRecordAction } from './useRecordAction'

const hooks = vi.hoisted(() => ({ active: false, next: 0, slots: [] as unknown[] }))

/** Keeps the state of one component called as a function, so its handlers can run without a page. */
vi.mock('react', async (importOriginal) => {
  const react = await importOriginal<typeof import('react')>()
  const real = { id: react.useId, ref: react.useRef, state: react.useState }
  const slot = (first: () => unknown) => {
    const at = hooks.next++
    if (!(at in hooks.slots)) hooks.slots[at] = first()
    return at
  }
  return {
    ...react,
    useId: () => (hooks.active ? 'id' : real.id()),
    useRef: (value: unknown) => (hooks.active ? hooks.slots[slot(() => ({ current: value }))] : real.ref(value)),
    useState: (initial: unknown) => {
      if (!hooks.active) return real.state(initial)
      const at = slot(() => (typeof initial === 'function' ? (initial as () => unknown)() : initial))
      return [hooks.slots[at], (next: unknown) => (hooks.slots[at] = typeof next === 'function' ? (next as (old: unknown) => unknown)(hooks.slots[at]) : next)]
    },
  }
})

type Props = Parameters<typeof ReasonModal<{ id: string; name: string }>>[0]
type AnyProps = { children?: ReactNode; footer?: ReactNode } & Record<string, unknown>

function elementsIn(node: ReactNode): ReactElement<AnyProps>[] {
  return Children.toArray(node).flatMap((child) => {
    if (!isValidElement<AnyProps>(child)) return []
    return [child, ...elementsIn(child.props.children), ...elementsIn(child.props.footer)]
  })
}

const textOf = (node: ReactNode): string =>
  Children.toArray(node)
    .map((child) => (isValidElement<AnyProps>(child) ? textOf(child.props.children) : String(child)))
    .join('')

function show(props: Props) {
  hooks.active = true
  hooks.next = 0
  const elements = elementsIn(ReasonModal(props))
  hooks.active = false
  const field = elements.find((e) => 'maxLength' in e.props)?.props
  const confirm = elements.find((e) => e.props.variant === 'primary')?.props
  return {
    field,
    confirm,
    alert: textOf(elements.find((e) => e.props.role === 'alert')),
    type: (value: string) => (field?.onChange as (e: object) => void)({ target: { value } }),
    press: async () => {
      ;(confirm?.onClick as () => void)()
      await new Promise((resolve) => setTimeout(resolve))
    },
  }
}

const props = (over: Partial<Props> = {}): Props => ({
  record: { id: 'r1', name: 'Amina Test' },
  onClose: vi.fn(),
  onConfirm: vi.fn(async () => true),
  fieldId: 'reason',
  title: 'Archive?',
  confirmLabel: 'Archive',
  placeholder: '',
  explain: (r) => r.name,
  ...over,
})

beforeEach(() => {
  hooks.slots.length = 0
})

describe('ReasonModal', () => {
  it('asks for 3 to 500 characters', async () => {
    const p = props()
    show(p).type('  ab  ')
    const short = show(p)
    expect(short.field).toMatchObject({ minLength: 3, maxLength: 500 })
    expect(short.confirm?.disabled).toBe(true)
    await short.press()
    expect(p.onConfirm).not.toHaveBeenCalled()
    short.type('  Moved away  ')
    await show(p).press()
    expect(p.onConfirm).toHaveBeenCalledWith(p.record, 'Moved away')
  })

  it('closes only once the change is saved', async () => {
    let answer: (saved: boolean) => void = () => undefined
    const p = props({ onConfirm: vi.fn(() => new Promise<boolean>((resolve) => (answer = resolve))) })
    show(p).type('Moved away')
    await show(p).press()
    expect(p.onClose).not.toHaveBeenCalled()
    expect(show(p).confirm?.disabled).toBe(true)
    await show(p).press()
    expect(p.onConfirm).toHaveBeenCalledTimes(1)
    answer(true)
    await new Promise((resolve) => setTimeout(resolve))
    expect(p.onClose).toHaveBeenCalledTimes(1)
  })

  it('stays open with the reason and the refusal when the change is refused', async () => {
    const p = props({ onConfirm: vi.fn(async () => false), refusal: 'Your access ended.' })
    expect(show(p).alert).toBe('')
    show(p).type('Moved away')
    await show(p).press()
    const after = show(p)
    expect(p.onClose).not.toHaveBeenCalled()
    expect(after.field?.value).toBe('Moved away')
    expect(after.alert).toBe('Your access ended.')
  })
})

describe('useRecordAction', () => {
  type Act = ReturnType<typeof useRecordAction>['act']

  function Probe({ affected, onRender }: Readonly<{ affected?: readonly QueryKey[]; onRender: (act: Act) => void }>) {
    onRender(useRecordAction('Changed.', null, affected).act)
    return null
  }

  function actWith(affected?: readonly QueryKey[]) {
    const client = new QueryClient()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    const acts: Act[] = []
    renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <Probe affected={affected} onRender={(act) => acts.push(act)} />
      </QueryClientProvider>,
    )
    return { act: acts[0], invalidate }
  }

  it('reloads only the queries it was given', async () => {
    const { act, invalidate } = actWith([['threads']])
    await expect(act(async () => 'sent', '')).resolves.toBe(true)
    expect(invalidate.mock.calls).toEqual([[{ queryKey: ['threads'] }]])
  })

  it('answers false when the change is refused', async () => {
    const { act } = actWith([['threads']])
    await expect(act(() => Promise.reject(new UserFacingError('No.')), 'Done')).resolves.toBe(false)
  })
})
