import { useId, useState, type SubmitEvent } from 'react'
import { MoneyField } from '@/components/ui/MoneyField'
import { inputClass } from '@/lib/formStyles'
import { currencies, formatMoney } from '@/lib/money'
import type { FundPool, PoolMovement } from '../api/types'
import type { usePoolMutations, useRefundMutations, useWithdrawalMutations } from '../hooks/usePools'
import { useStartedFrom } from '../hooks/useStartedFrom'
import { changesOf, minorOf, poolInput, poolLabels, poolValues, type PoolValues } from '../model/drafts'
import { POOL_WORDS } from '../model/errors'
import { depositProblem, MAX_POOL_CODE, MAX_POOL_NAME, MAX_REFERENCE, MAX_TEXT, poolProblem, refundProblem, withdrawalProblem } from '../model/validation'
import { EditNotice, ErrorNote, Field, FormPanel } from './parts'

/**
 * The mutations are held by the page, so closing and reopening a form after a lost answer retries the same
 * change instead of moving the money twice.
 */
interface FormProps<M> {
  mutations: M
  onClose: () => void
  onSaved: () => void
}

type PoolMutations = ReturnType<typeof usePoolMutations>

export function PoolForm({ mutations, isNew, latest, onClose, onSaved }: Readonly<FormProps<PoolMutations> & { isNew: boolean; latest: FundPool | null }>) {
  const formId = useId()
  const { form, create, update } = mutations
  const started = useStartedFrom(isNew, latest)
  const [values, setValues] = useState(() => poolValues(latest))
  const blocked = started.newer !== null || started.isGone
  const set = (change: Partial<PoolValues>) => setValues((v) => ({ ...v, ...change }))

  const save = (row: FundPool | null) => {
    const input = poolInput(values)
    const problem = poolProblem(input)
    if (problem) return form.refuse(problem)
    if (!row) return create(input, onSaved)
    const { code, name } = changesOf(poolInput(poolValues(row)), input)
    if (code === undefined && name === undefined) return onClose()
    update(row, { ...(code !== undefined && { code }), ...(name !== undefined && { name }) }, onSaved)
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (!form.busy && !blocked) save(started.base)
  }

  return (
    <FormPanel
      id={formId}
      title={isNew ? 'New fund pool' : 'Edit fund pool'}
      subtitle={isNew ? 'A pool starts empty and keeps its currency for good.' : undefined}
      submitLabel="Save"
      form={form}
      blocked={blocked}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <EditNotice
          started={started}
          form={form}
          mine={values}
          valuesOf={poolValues}
          labels={poolLabels}
          words={POOL_WORDS}
          onTakeTheirs={setValues}
          onKeepMine={save}
          onClose={onClose}
        />
        <fieldset disabled={form.busy || blocked} className="space-y-4">
          <Field label={poolLabels.code} hint="Shown on exports, such as GENERAL.">
            <input className={inputClass} value={values.code} maxLength={MAX_POOL_CODE} onChange={(e) => set({ code: e.target.value.toUpperCase() })} autoFocus />
          </Field>
          <Field label={poolLabels.name}>
            <input className={inputClass} value={values.name} maxLength={MAX_POOL_NAME} onChange={(e) => set({ name: e.target.value })} />
          </Field>
          {isNew && (
            <div role="group" aria-label="Currency" className="flex gap-2">
              {currencies.map((currency) => (
                <label key={currency} className="flex items-center gap-2 text-sm text-ink">
                  <input type="radio" name={`${formId}-currency`} checked={values.currency === currency} onChange={() => set({ currency })} />
                  {currency}
                </label>
              ))}
            </div>
          )}
        </fieldset>
      </form>
    </FormPanel>
  )
}

export function DepositForm({ pool, mutations, onClose, onSaved }: Readonly<FormProps<PoolMutations> & { pool: FundPool }>) {
  const formId = useId()
  const { form, deposit } = mutations
  const [amount, setAmount] = useState('')
  const [reference, setReference] = useState('')

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    const input = { amount_minor: minorOf(amount), reference: reference.trim() }
    const problem = depositProblem(input)
    if (problem) return form.refuse(problem)
    deposit(pool.id, input, onSaved)
  }

  return (
    <FormPanel
      id={formId}
      title={`Deposit into ${pool.name}`}
      subtitle="The ledger keeps every deposit for good. A mistake is put right with a withdrawal, not by changing it."
      submitLabel="Record deposit"
      form={form}
      blocked={false}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <fieldset disabled={form.busy} className="space-y-4">
          <MoneyField label="Amount" currency={pool.currency} currencies={[pool.currency]} onCurrency={() => undefined} amount={amount} onAmount={setAmount} disabled={form.busy} />
          <Field label="Bank or receipt reference, if there is one">
            <input className={inputClass} value={reference} maxLength={MAX_REFERENCE} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </fieldset>
      </form>
    </FormPanel>
  )
}

export function RefundForm({ payment, mutations, onClose, onSaved }: Readonly<FormProps<ReturnType<typeof useRefundMutations>> & { payment: PoolMovement }>) {
  const formId = useId()
  const { form, refund } = mutations
  const [amount, setAmount] = useState('')
  const [reference, setReference] = useState('')

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    const input = { amount_minor: minorOf(amount), reference: reference.trim() }
    const problem = refundProblem(input, payment.refundable_minor)
    if (problem) return form.refuse(problem)
    refund(payment, input, onSaved)
  }

  return (
    <FormPanel
      id={formId}
      title="Record money that came back"
      subtitle={`${formatMoney(payment.refundable_minor, payment.currency)} of this payment can still come back. It is added to the pool now, at what it cost when it was paid. The ledger keeps it for good.`}
      submitLabel="Record refund"
      form={form}
      blocked={false}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <fieldset disabled={form.busy} className="space-y-4">
          <MoneyField label="Amount" currency={payment.currency} currencies={[payment.currency]} onCurrency={() => undefined} amount={amount} onAmount={setAmount} disabled={form.busy} />
          <Field label="Bank or receipt reference, if there is one">
            <input className={inputClass} value={reference} maxLength={MAX_REFERENCE} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </fieldset>
      </form>
    </FormPanel>
  )
}

export function WithdrawalForm({ pool, mutations, onClose, onSaved }: Readonly<FormProps<ReturnType<typeof useWithdrawalMutations>> & { pool: FundPool }>) {
  const formId = useId()
  const { form, ask } = mutations
  const [amount, setAmount] = useState('')
  const [purpose, setPurpose] = useState('')
  const [reference, setReference] = useState('')
  const isShort = minorOf(amount) > pool.balance_minor

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    const input = { amount_minor: minorOf(amount), purpose: purpose.trim(), reference: reference.trim() }
    const problem = withdrawalProblem(input)
    if (problem) return form.refuse(problem)
    ask(pool.id, input, onSaved)
  }

  return (
    <FormPanel
      id={formId}
      title={`Ask for money from ${pool.name}`}
      subtitle="A second person approves this and a third pays it out. Nothing leaves the pool before then."
      submitLabel="Send request"
      form={form}
      blocked={false}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <fieldset disabled={form.busy} className="space-y-4">
          <MoneyField label="Amount" currency={pool.currency} currencies={[pool.currency]} onCurrency={() => undefined} amount={amount} onAmount={setAmount} disabled={form.busy} />
          {isShort && (
            <p role="status" className="text-xs text-ink-soft">
              The pool holds {formatMoney(pool.balance_minor, pool.currency)} now. It has to hold the full amount before this can be paid out.
            </p>
          )}
          <Field label="What it is for">
            <input className={inputClass} value={purpose} maxLength={MAX_TEXT} onChange={(e) => setPurpose(e.target.value)} />
          </Field>
          <Field label="Reference, if there is one">
            <input className={inputClass} value={reference} maxLength={MAX_REFERENCE} onChange={(e) => setReference(e.target.value)} />
          </Field>
        </fieldset>
      </form>
    </FormPanel>
  )
}
