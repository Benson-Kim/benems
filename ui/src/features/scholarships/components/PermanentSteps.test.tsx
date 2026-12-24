import { Children, isValidElement, type ReactElement, type ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { STEP_UP_STILL_REFUSED } from '@/components/auth/useStepUpGate'
import { stubMemoryStorage } from '@/lib/testStorage'
import { staffApi } from '../api/staffApi'
import { aCase, anAward } from '../testCases'
import { hookOnce, settled } from '../testHooks'
import { StepForm } from './CaseStepsSection'
import { ConfirmDialog, ErrorNote } from './parts'
import { LeaveForm } from './ReviewerAssignmentsSection'

const state = vi.hoisted(() => ({ isAsking: false, ask: vi.fn(), stopAsking: vi.fn(), gateFailure: null as string | null }))

vi.mock('../hooks/useAsking', () => ({ useAsking: () => state }))
// A form renders once here, so what would be typed into it is taken as given.
vi.mock('../model/validation', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../model/validation')>()),
  reasonProblem: () => null,
}))
vi.mock('@/components/auth/useStepUpGate', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/components/auth/useStepUpGate')>()),
  useStepUpGate: () => ({
    requireStepUp: (action: () => unknown) => void action(),
    prompt: null,
    modal: null,
    failure: state.gateFailure,
    clearFailure: () => undefined,
  }),
}))

type Props = Record<string, unknown> & { children?: ReactNode }

function find(node: ReactNode, type: unknown): ReactElement<Props>[] {
  return Children.toArray(node).flatMap((child) =>
    isValidElement<Props>(child) ? [...(child.type === type ? [child] : []), ...find(child.props.children, type)] : [],
  )
}

function shown(node: ReactNode) {
  const [dialog] = find(node, ConfirmDialog)
  const [form] = find(node, 'form')
  return {
    dialog: dialog.props as unknown as Parameters<typeof ConfirmDialog>[0],
    notes: find(node, ErrorNote),
    submit: () => (form.props.onSubmit as (event: { preventDefault: () => void }) => void)({ preventDefault: () => undefined }),
  }
}

const detail = aCase({ award: anAward() }, { can_manage: true })
const reviewer = detail.assignments[0]
const step = (name: 'WITHDRAW' | 'REQUEST_INFORMATION') => shown(hookOnce(() => StepForm({ detail, step: name, onDone: () => undefined })))
const leave = (kind: 'remove' | 'conflict') => shown(hookOnce(() => LeaveForm({ detail, reviewer, kind, onDone: () => undefined })))

const permanent = [
  ['withdrawing', () => step('WITHDRAW'), 'moveApplication', /cannot be reopened/],
  ['recording a conflict', () => leave('conflict'), 'declareConflict', /cannot be undone.*never review or decide/],
] as const

beforeEach(() => {
  stubMemoryStorage()
  Object.assign(state, { isAsking: false, gateFailure: null })
  state.ask.mockClear()
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe.each(permanent)('%s', (_name, open, method, warning) => {
  it('asks first and sends nothing until it is confirmed', async () => {
    const send = vi.spyOn(staffApi, method).mockRejectedValue(new Error('offline'))
    const closed = open()
    expect(closed.dialog.asking).toBeNull()
    closed.submit()
    await settled()
    expect(state.ask).toHaveBeenCalledOnce()
    expect(send).not.toHaveBeenCalled()

    state.isAsking = true
    const asking = open()
    expect(asking.dialog.asking).toMatchObject({ permanent: true, consequence: expect.stringMatching(warning) as string })
    asking.dialog.onConfirm()
    await settled()
    expect(send).toHaveBeenCalledOnce()
  })

  it('shows a check that is still refused inside the dialog, and nowhere behind it', () => {
    Object.assign(state, { isAsking: true, gateFailure: STEP_UP_STILL_REFUSED })
    const { dialog, notes } = open()
    expect(dialog.form.error).toBe(STEP_UP_STILL_REFUSED)
    expect(notes).toEqual([])
  })
})

describe('steps that can be taken back', () => {
  it.each([
    ['asking for information', () => step('REQUEST_INFORMATION'), 'moveApplication'],
    ['removing a reviewer', () => leave('remove'), 'changeAssignment'],
  ] as const)('%s is sent at once', async (_name, open, method) => {
    const send = vi.spyOn(staffApi, method).mockRejectedValue(new Error('offline'))
    open().submit()
    await settled()
    expect(send).toHaveBeenCalledOnce()
    expect(state.ask).not.toHaveBeenCalled()
  })
})
