import { useId, useState, type SubmitEvent } from 'react'
import { Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { MoneyField } from '@/components/ui/MoneyField'
import { Segmented } from '@/components/ui/Segmented'
import { Select } from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/Toggles'
import { inputClass, labelClass } from '@/lib/formStyles'
import { currencies } from '@/lib/money'
import type { FiscalPeriod, LedgerAccount, Voucher } from '../api/ledgerTypes'
import { useAccounts, useFiscalYears, useLedgerAccess, type VoucherMutations } from '../hooks/useLedger'
import { FUNCTIONAL_CURRENCY } from '../model/fx'
import { balanceProblem, balancesOf, MAX_LINES, MIN_LINES, moneyText } from '../model/ledger'
import { NO_NAMES, periodName, SEALED } from '../model/ledgerViews'
import {
  accountsForVouchers,
  amountsOf,
  blankLine,
  dayWithin,
  draftOf,
  draftProblem,
  needsRate,
  periodsForVouchers,
  voucherInput,
  type LineDraft,
  type Side,
  type VoucherDraft,
} from '../model/voucherDraft'
import { MAX_TEXT } from '../model/validation'
import { ErrorNote, Field, FormPanel, LoadFailure, QuietNote } from './parts'

interface Props {
  /** The draft being changed, or null for a new one. */
  voucher: Voucher | null
  mutations: VoucherMutations
  onClose: () => void
  onSaved: () => void
}

/** Writes a voucher. The accounts and open periods are read first, because every choice in it is one of those. */
export function VoucherForm(props: Readonly<Props>) {
  const accounts = useAccounts()
  const years = useFiscalYears()
  if (accounts.data && years.data) {
    return <Composer {...props} accounts={accountsForVouchers(accounts.data.items)} periods={periodsForVouchers(years.data.items)} />
  }
  const failed = accounts.isError || years.isError
  if (!failed) return <QuietNote>Loading accounts and periods…</QuietNote>
  return (
    <LoadFailure
      message="The accounts and periods could not be loaded, so no voucher can be written."
      retry={() => Promise.all([accounts.refetch(), years.refetch()])}
      busy={accounts.isFetching || years.isFetching}
    />
  )
}

function Composer({ voucher, mutations, onClose, onSaved, accounts, periods }: Readonly<Props & { accounts: LedgerAccount[]; periods: FiscalPeriod[] }>) {
  const formId = useId()
  const { form, create, update } = mutations
  const { isCleared } = useLedgerAccess()
  const [draft, setDraft] = useState(() => draftOf(voucher, periods))
  const [nextKey, setNextKey] = useState(draft.lines.length)
  const set = (change: Partial<VoucherDraft>) => setDraft((d) => ({ ...d, ...change }))
  const setLine = (key: number, change: Partial<LineDraft>) => setDraft((d) => ({ ...d, lines: d.lines.map((line) => (line.key === key ? { ...line, ...change } : line)) }))
  const period = periods.find((p) => p.id === draft.periodId)

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy || form.isOutdated) return
    const problem = draftProblem(draft, periods)
    if (problem) return form.refuse(problem)
    const input = voucherInput(draft, isCleared)
    if (voucher) update(voucher, input, onSaved)
    else create(input, onSaved)
  }

  return (
    <FormPanel
      id={formId}
      title={voucher ? 'Edit voucher' : 'New voucher'}
      subtitle="It stays a draft until you submit it, and reaches the ledger once another person approves it."
      submitLabel="Save draft"
      form={form}
      blocked={form.isOutdated}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <fieldset disabled={form.busy} className="space-y-4">
          <Field label="What it is for" hint={NO_NAMES}>
            <input className={inputClass} value={draft.description} maxLength={MAX_TEXT} onChange={(e) => set({ description: e.target.value })} autoFocus />
          </Field>
          <Field label="Fiscal period">
            <Select
              value={draft.periodId}
              onChange={(periodId) => {
                const chosen = periods.find((p) => p.id === periodId)
                set({ periodId, day: chosen ? dayWithin(chosen) : '' })
              }}
            >
              <option value="" disabled>
                Choose a period
              </option>
              {periods.map((p) => (
                <option key={p.id} value={p.id}>
                  {periodName(p)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Accounting date">
            <DateField value={draft.day} onChange={(day) => set({ day })} min={period?.starts_on} max={period?.ends_on} disabled={form.busy || !period} label="Accounting date" />
          </Field>
          <SealChoice isCleared={isCleared} isSealed={draft.isSealed} onChange={(isSealed) => set({ isSealed })} />
          <div className="space-y-3">
            {draft.lines.map((line, place) => (
              <LineFields
                key={line.key}
                line={line}
                place={place + 1}
                accounts={accounts}
                disabled={form.busy}
                onChange={(change) => setLine(line.key, change)}
                onRemove={draft.lines.length > MIN_LINES ? () => set({ lines: draft.lines.filter((other) => other.key !== line.key) }) : null}
              />
            ))}
          </div>
          <Button
            type="button"
            size="sm"
            disabled={draft.lines.length >= MAX_LINES}
            onClick={() => {
              set({ lines: [...draft.lines, blankLine(nextKey, 'Debit')] })
              setNextKey(nextKey + 1)
            }}
          >
            <Plus className="size-4" aria-hidden="true" />
            Line
          </Button>
        </fieldset>
        <Balance lines={draft.lines} />
        {needsRate(draft.lines) && (
          <QuietNote>An amount that is not in {FUNCTIONAL_CURRENCY} needs an exchange rate for the accounting date. Without one this voucher can be saved but not submitted.</QuietNote>
        )}
      </form>
    </FormPanel>
  )
}

/** Offered to people cleared for safeguarding only. Everyone else is told whom to ask, or they would write it here. */
export function SealChoice({ isCleared, isSealed, onChange }: Readonly<{ isCleared: boolean; isSealed: boolean; onChange: (isSealed: boolean) => void }>) {
  const hintId = useId()
  if (!isCleared) {
    return <QuietNote>Costs of a safeguarding matter do not belong here, where everyone in finance reads them. Ask someone in finance who is cleared for safeguarding to record them.</QuietNote>
  }
  return (
    <div className="space-y-1.5">
      <Checkbox label={SEALED} checked={isSealed} aria-describedby={hintId} onChange={(e) => onChange(e.target.checked)} />
      <p id={hintId} className="text-xs text-ink-soft">
        Seal it before you save it the first time. Only people cleared for safeguarding see it, and one of them has to approve it. An entry in the ledger can never be sealed later.
      </p>
    </div>
  )
}

interface LineFieldsProps {
  line: LineDraft
  place: number
  accounts: readonly LedgerAccount[]
  disabled: boolean
  onChange: (change: Partial<LineDraft>) => void
  onRemove: (() => void) | null
}

function LineFields({ line, place, accounts, disabled, onChange, onRemove }: Readonly<LineFieldsProps>) {
  const lock = accounts.find((a) => a.id === line.accountId)?.currency_lock ?? null
  return (
    <div role="group" aria-label={`Line ${place}`} className="space-y-3 rounded-lg border border-line p-3">
      <div className="flex items-center justify-between">
        <span className={labelClass}>Line {place}</span>
        {onRemove && (
          <Button type="button" size="sm" aria-label={`Remove line ${place}`} onClick={onRemove}>
            <Trash2 className="size-4" aria-hidden="true" />
          </Button>
        )}
      </div>
      <Select
        aria-label={`Account of line ${place}`}
        value={line.accountId}
        onChange={(accountId) => {
          const held = accounts.find((a) => a.id === accountId)?.currency_lock
          onChange({ accountId, ...(held && { currency: held }) })
        }}
      >
        <option value="" disabled>
          Choose an account
        </option>
        {accounts.map((a) => (
          <option key={a.id} value={a.id}>
            {a.code} {a.name}
          </option>
        ))}
      </Select>
      <div className="flex flex-wrap items-end gap-3">
        <Segmented<Side> aria-label={`Side of line ${place}`} size="field" value={line.side} options={['Debit', 'Credit']} onChange={(side) => onChange({ side })} disabled={disabled} />
        <div className="min-w-56 flex-1">
          <MoneyField
            label={`Amount of line ${place}`}
            currency={line.currency}
            currencies={lock ? [lock] : currencies}
            onCurrency={(currency) => onChange({ currency })}
            amount={line.amount}
            onAmount={(amount) => onChange({ amount })}
            disabled={disabled}
          />
        </div>
      </div>
    </div>
  )
}

function Balance({ lines }: Readonly<{ lines: readonly LineDraft[] }>) {
  const amounts = amountsOf(lines)
  const problem = balanceProblem(amounts)
  return (
    <div role="status" className="space-y-1 text-xs text-ink-soft">
      {balancesOf(amounts).map(({ currency, debit, credit }) => (
        <p key={currency} className="tabular-nums">
          Debits {moneyText(debit, currency)}, credits {moneyText(credit, currency)}
        </p>
      ))}
      <p className={problem ? 'text-warning' : 'text-success'}>{problem ?? 'This entry balances.'}</p>
    </div>
  )
}
