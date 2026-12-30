import { Children, isValidElement, type ReactElement, type ReactNode } from 'react'
import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { signedInUser } from '@/lib/session'
import { stubMemoryStorage } from '@/lib/testStorage'
import { financeKeys } from '../api/keys'
import { ALLOCATION_WORDS } from '../model/errors'
import { confirmArchiveRecord, confirmPayWithdrawal, confirmRejectWithdrawal, type Confirmation } from '../model/viewModels'
import { hookOnce } from '../testHooks'
import { anAllocation, aPayment, aPool, aRecord, aWithdrawal } from '../testRecords'
import { ConfirmActionDialog } from './ConfirmActionDialog'
import { DisbursementDialog } from './DisbursementDialog'
import { ErrorNote, FormPanel } from './parts'
import { RefundForm } from './PoolForms'

type Props = Record<string, unknown> & { children?: ReactNode }

function find(node: ReactNode, type: unknown): ReactElement<Props>[] {
  return Children.toArray(node).flatMap((child) =>
    isValidElement<Props>(child)
      ? [...(child.type === type ? [child] : []), ...find(child.props.children, type), ...find(child.props.footer as ReactNode, type)]
      : [],
  )
}

const partsOf = (tree: ReactNode) => {
  const [back, confirm] = find(tree, Button).map((b) => b.props as { disabled?: boolean; variant?: string; children?: ReactNode; onClick: () => void })
  const [modal] = find(tree, Modal).map((m) => m.props as unknown as Parameters<typeof Modal>[0])
  const [note] = find(tree, ErrorNote).map((n) => n.props.message)
  return { modal, back, confirm, note }
}

const idle = { busy: false, error: null as string | null, isOutdated: false }

beforeEach(() => {
  stubMemoryStorage()
})
afterEach(() => {
  vi.unstubAllGlobals()
})

describe('the question asked before a step', () => {
  function dialog(asking: Confirmation | null, form = idle) {
    const onConfirm = vi.fn()
    const onClose = vi.fn()
    return { ...partsOf(hookOnce(() => ConfirmActionDialog({ asking, form, onConfirm, onClose }))), onConfirm, onClose }
  }
  const payOut = confirmPayWithdrawal(aWithdrawal())

  it('is closed until something is asked, then says what will happen', () => {
    expect(dialog(null).modal.open).toBe(false)
    expect(dialog(payOut).modal).toMatchObject({ open: true, title: 'Pay out KES 4,000.00?' })
  })

  it('confirms once it is answered', () => {
    const { confirm, onConfirm } = dialog(payOut)
    expect(confirm).toMatchObject({ disabled: false, variant: 'danger' })
    confirm.onClick()
    expect(onConfirm).toHaveBeenCalledOnce()
  })

  it.each([confirmArchiveRecord(aRecord()), confirmRejectWithdrawal(aWithdrawal())])('sends nothing while a needed reason is missing: $title', (asking) => {
    const { confirm, onConfirm } = dialog(asking)
    confirm.onClick()
    expect(onConfirm).not.toHaveBeenCalled()
  })

  it('cannot be closed or answered twice while the save is on its way', () => {
    const { modal, back, confirm, onClose } = dialog(payOut, { ...idle, busy: true })
    modal.onClose()
    expect(onClose).not.toHaveBeenCalled()
    expect([back.disabled, confirm.disabled]).toEqual([true, true])
  })

  it('shows a refusal inside itself, and cannot be confirmed again once the record moved on', () => {
    const refused = dialog(payOut, { ...idle, error: 'This fund pool does not hold enough for that amount.' })
    expect(refused).toMatchObject({ note: 'This fund pool does not hold enough for that amount.', confirm: { disabled: false } })
    expect(dialog(payOut, { ...idle, error: 'Moved on', isOutdated: true })).toMatchObject({ confirm: { disabled: true }, back: { children: 'Close' } })
  })
})

describe('paying an allocation', () => {
  const allocation = anAllocation({ status: 'APPROVED' })

  function dialog(own: Partial<typeof idle> = {}) {
    const client = new QueryClient()
    client.setQueryData(financeKeys(signedInUser.sessionEpoch).poolList(false), { pages: [{ items: [aPool(), aPool({ id: 'usd', currency: 'USD', name: 'Dollar fund' })], next_cursor: null }], pageParams: [null] })
    const form = { ...idle, ...own, refuse: vi.fn(), clear: vi.fn(), modal: <></> }
    const pay = vi.fn()
    const onClose = vi.fn()
    const tree = hookOnce(() => DisbursementDialog({ allocation, mutations: { form, pay }, onClose, onPaid: vi.fn() }), client)
    return { ...partsOf(tree), tree, form, pay, onClose }
  }

  it('says it is for good, before anything is sent', () => {
    const { modal, confirm, pay, form } = dialog()
    expect(modal.title).toBe('Pay KES 3,000.00?')
    expect(confirm).toMatchObject({ variant: 'danger', children: 'Pay for good' })
    confirm.onClick()
    expect(pay).not.toHaveBeenCalled()
    expect(form.refuse).toHaveBeenCalledWith('Choose the fund pool this is paid from.')
  })

  it('offers only pools that hold the same currency', () => {
    const names = find(dialog().tree, 'option').map((o) => String(o.props.value))
    expect(names).toEqual(['pool-1'])
  })

  it('stays open while paying, and shows a refusal inside itself', () => {
    const paying = dialog({ busy: true })
    paying.modal.onClose()
    expect(paying.onClose).not.toHaveBeenCalled()
    expect(paying.confirm.disabled).toBe(true)
    expect(dialog({ error: ALLOCATION_WORDS.stale, isOutdated: true })).toMatchObject({ note: ALLOCATION_WORDS.stale, confirm: { disabled: true } })
  })
})

describe('recording money that came back', () => {
  it('says how much can still come back, and sends nothing without an amount', () => {
    const form = { ...idle, refuse: vi.fn(), clear: vi.fn(), modal: <></> }
    const record = vi.fn()
    const tree = hookOnce(() => RefundForm({ payment: aPayment({ refundable_minor: 150_000 }), mutations: { form, record, confirm: vi.fn(), reject: vi.fn() }, onClose: vi.fn(), onSaved: vi.fn() }))
    const [panel] = find(tree, FormPanel).map((p) => p.props)
    expect(panel.subtitle).toContain('KES 1,500.00 of this payment can still come back')
    expect(panel.subtitle).toContain('once a second person has found it on the bank statement')
    const [entry] = find(tree, 'form').map((f) => f.props as { onSubmit: (e: unknown) => void })
    entry.onSubmit({ preventDefault: vi.fn() })
    expect(form.refuse).toHaveBeenCalledOnce()
    expect(record).not.toHaveBeenCalled()
  })
})
