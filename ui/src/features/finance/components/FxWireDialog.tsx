import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { MoneyField } from '@/components/ui/MoneyField'
import { Select } from '@/components/ui/Select'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import { inputClass } from '@/lib/formStyles'
import { formatMoney } from '@/lib/money'
import type { FundPool } from '../api/types'
import { useLatestQuote, type TransferMutations } from '../hooks/useFx'
import { minorOf } from '../model/drafts'
import { FUNCTIONAL_CURRENCY, FxRefusedError, type SettlementLeg } from '../model/fx'
import { emptyWire, needsFunctionalRate, pairText, planWire, poolsProblem, type WirePlan, type WireValues } from '../model/fxViews'
import { NO_NAMES } from '../model/ledgerViews'
import { MAX_REFERENCE } from '../model/validation'
import { LedgerMoney } from './ledgerParts'
import { ErrorNote, Field, QuietNote } from './parts'

const steps = ['Pools', 'Amount and fees', 'Check'] as const
const LAST = steps.length - 1

interface Props {
  pools: readonly FundPool[]
  /** The pool the dialog was opened on. */
  sourceId: string
  mutations: TransferMutations
  onClose: () => void
  onSaved: () => void
}

/** Starts a wire in three steps. The last shows what the ledger will hold once it is settled. */
export function FxWireDialog({ pools, sourceId, mutations, onClose, onSaved }: Readonly<Props>) {
  const { form, start } = mutations
  const [step, setStep] = useState(0)
  const [values, setValues] = useState<WireValues>({ ...emptyWire, sourceId })
  const set = (change: Partial<WireValues>) => setValues((v) => ({ ...v, ...change }))
  const source = pools.find((p) => p.id === values.sourceId) ?? null
  const dest = pools.find((p) => p.id === values.destId) ?? null

  const from = source?.currency ?? FUNCTIONAL_CURRENCY
  const direct = useLatestQuote(from, dest?.currency ?? from)
  const isCrossed = source !== null && dest !== null && needsFunctionalRate(source, dest)
  const functional = useLatestQuote(from, FUNCTIONAL_CURRENCY, isCrossed)
  const isLoading = direct.isFetching || functional.isFetching
  const unread = direct.error ?? functional.error

  const planned = (): WirePlan | null => {
    const problem = poolsProblem(source, dest)
    if (problem || !source || !dest) {
      form.refuse(problem ?? '')
      return null
    }
    if (unread) {
      form.refuse(unread.message || 'The exchange rate could not be loaded. Try again.')
      return null
    }
    try {
      return planWire(values, source, dest, { direct: direct.data ?? null, functional: functional.data ?? null })
    } catch (err) {
      if (!(err instanceof FxRefusedError)) throw err
      form.refuse(err.message)
      return null
    }
  }

  const go = (to: number) => {
    form.clear()
    setStep(to)
  }
  const next = () => {
    form.clear()
    if (step === 0) {
      const problem = poolsProblem(source, dest)
      return problem ? form.refuse(problem) : setStep(1)
    }
    const plan = planned()
    if (!plan) return
    if (step < LAST) setStep(step + 1)
    else start(plan.input, onSaved)
  }
  const close = () => {
    if (!form.busy) onClose()
  }

  return (
    <Modal
      open
      onClose={close}
      title="Move money between currencies"
      size="lg"
      footer={
        <>
          <Button disabled={form.busy} onClick={step === 0 ? close : () => go(step - 1)}>
            {step === 0 ? 'Close' : 'Back'}
          </Button>
          <Button variant="primary" disabled={form.busy || (step > 0 && isLoading)} onClick={next}>
            {form.busy ? 'Saving…' : step === LAST ? 'Send for approval' : 'Next'}
          </Button>
        </>
      }
    >
      <div className="space-y-4">
        <ol className="flex flex-wrap gap-4 text-xs">
          {steps.map((name, place) => (
            <li key={name} aria-current={place === step ? 'step' : undefined} className={place === step ? 'font-semibold text-ink' : 'text-ink-soft'}>
              {place + 1}. {name}
            </li>
          ))}
        </ol>
        <p role="status" className="sr-only">
          Step {step + 1} of {steps.length}: {steps[step]}
        </p>
        <ErrorNote message={form.error} />
        {step === 0 && <PoolStep pools={pools} source={source} dest={dest} onChange={set} />}
        {step > 0 && source && dest && (
          <RateNote isLoading={isLoading} lines={[direct.data, ...(isCrossed ? [functional.data] : [])]} missing={`No ${source.currency} to ${dest.currency} rate is in use.`} />
        )}
        {step === 1 && source && dest && <AmountStep source={source} dest={dest} values={values} onChange={set} disabled={form.busy} />}
        {step === LAST && source && dest && !isLoading && (
          <CheckStep plan={planOrNull(() => planWire(values, source, dest, { direct: direct.data ?? null, functional: functional.data ?? null }))} source={source} dest={dest} />
        )}
        {form.modal}
      </div>
    </Modal>
  )
}

function planOrNull(plan: () => WirePlan): WirePlan | string {
  try {
    return plan()
  } catch (err) {
    if (err instanceof FxRefusedError) return err.message
    throw err
  }
}

interface PoolStepProps {
  pools: readonly FundPool[]
  source: FundPool | null
  dest: FundPool | null
  onChange: (change: Partial<WireValues>) => void
}

function PoolStep({ pools, source, dest, onChange }: Readonly<PoolStepProps>) {
  const choices = (offered: readonly FundPool[]) =>
    offered.map((p) => (
      <option key={p.id} value={p.id}>
        {p.name}: {formatMoney(p.balance_minor, p.currency)}
      </option>
    ))
  return (
    <div className="space-y-4">
      <Field label="Money leaves">
        <Select value={source?.id ?? ''} onChange={(id) => onChange({ sourceId: id, destId: '' })}>
          <option value="">Choose a fund pool</option>
          {choices(pools)}
        </Select>
      </Field>
      <Field label="Money goes to" hint="Only pools that hold another currency.">
        <Select value={dest?.id ?? ''} onChange={(id) => onChange({ destId: id })}>
          <option value="">Choose a fund pool</option>
          {choices(pools.filter((p) => p.currency !== source?.currency))}
        </Select>
      </Field>
    </div>
  )
}

function RateNote({ isLoading, lines, missing }: Readonly<{ isLoading: boolean; lines: readonly (Parameters<typeof pairText>[0] & { effective_date: string } | null | undefined)[]; missing: string }>) {
  if (isLoading) return <QuietNote>Loading the exchange rate…</QuietNote>
  const found = lines.filter((q) => q !== null && q !== undefined)
  if (found.length < lines.length) return <QuietNote>{found.length === 0 ? missing : 'A rate to shillings is missing.'} Record one under Exchange rates first.</QuietNote>
  return <QuietNote>{found.map((q) => `${pairText(q)}, ${formatDate(q.effective_date)}`).join('. ')}</QuietNote>
}

interface AmountStepProps {
  source: FundPool
  dest: FundPool
  values: WireValues
  onChange: (change: Partial<WireValues>) => void
  disabled: boolean
}

function AmountStep({ source, dest, values, onChange, disabled }: Readonly<AmountStepProps>) {
  const money = (label: string, currency: FundPool['currency'], field: 'amount' | 'wireFee' | 'intermediaryFee' | 'receivingFee') => (
    <MoneyField label={label} currency={currency} currencies={[currency]} onCurrency={() => undefined} amount={values[field]} onAmount={(text) => onChange({ [field]: text })} disabled={disabled} />
  )
  return (
    <div className="space-y-4">
      {money('Amount leaving the pool, fees included', source.currency, 'amount')}
      {minorOf(values.amount) > source.balance_minor && (
        <p role="status" className="text-xs text-ink-soft">
          The pool holds {formatMoney(source.balance_minor, source.currency)} now. It has to hold the full amount before this can be settled.
        </p>
      )}
      <div className="grid gap-4 sm:grid-cols-3">
        {money('Sending bank fee', source.currency, 'wireFee')}
        {money('Intermediary bank fee', source.currency, 'intermediaryFee')}
        {money('Receiving bank fee', dest.currency, 'receivingFee')}
      </div>
      <Field label="Bank reference, if there is one" hint={NO_NAMES}>
        <input className={inputClass} value={values.reference} maxLength={MAX_REFERENCE} disabled={disabled} onChange={(e) => onChange({ reference: e.target.value })} />
      </Field>
    </div>
  )
}

type PlacedLeg = SettlementLeg & { place: number }
const legNames: Record<string, string> = { '1010': 'Bank account', '1015': 'Bank account', '1016': 'Bank account', '1020': 'Bank account', '1095': 'Currency exchange', '5810': 'Bank fees' }
const amountOn = (side: SettlementLeg['side'], header: string): Column<PlacedLeg> => ({
  header,
  align: 'right',
  accessor: (leg) => (leg.side === side ? <LedgerMoney minor={leg.amountMinor} currency={leg.currency} /> : null),
})
const legColumns: Column<PlacedLeg>[] = [
  { header: 'Account', accessor: (leg) => `${leg.accountCode} ${legNames[leg.accountCode.slice(0, 4)] ?? ''}` },
  amountOn('DEBIT', 'Debit'),
  amountOn('CREDIT', 'Credit'),
]

function CheckStep({ plan, source, dest }: Readonly<{ plan: WirePlan | string; source: FundPool; dest: FundPool }>) {
  if (typeof plan === 'string') return <ErrorNote message={plan} />
  const { settlement, input } = plan
  const figures = [
    [`Leaves ${source.name}`, BigInt(input.source_debited_minor), source.currency],
    ['Converted after fees', settlement.netConvertedMinor, source.currency],
    ['Bought', settlement.grossDestMinor, dest.currency],
    [`Arrives in ${dest.name}`, settlement.settledDestMinor, dest.currency],
  ] as const
  return (
    <div className="space-y-4">
      <dl className="grid gap-3 text-sm sm:grid-cols-2">
        {figures.map(([label, minor, currency]) => (
          <div key={label}>
            <dt className="text-xs text-ink-soft">{label}</dt>
            <dd className="font-semibold text-ink">
              <LedgerMoney minor={minor} currency={currency} />
            </dd>
          </div>
        ))}
      </dl>
      <div className="space-y-2">
        <h3 className="text-xs font-semibold text-ink">What the ledger will hold once it is settled</h3>
        <Table columns={legColumns} rows={settlement.legs.map((leg, place) => ({ ...leg, place }))} rowKey={(leg) => leg.place} />
      </div>
      <QuietNote>Someone else has to approve this, and someone other than you records that the money arrived. No money moves before then.</QuietNote>
    </div>
  )
}
