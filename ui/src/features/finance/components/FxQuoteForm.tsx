import { useId, useState, type SubmitEvent } from 'react'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { orgTodayIso } from '@/lib/dates'
import { inputClass } from '@/lib/formStyles'
import { currencies, type Currency } from '@/lib/money'
import type { FxQuote } from '../api/fxTypes'
import { useLatestQuote, type QuoteMutations } from '../hooks/useFx'
import { FUNCTIONAL_CURRENCY, FxRefusedError } from '../model/fx'
import { MAX_QUOTE_SOURCE, quoteInput, quoteNotice, type QuoteValues } from '../model/fxViews'
import { NO_NAMES } from '../model/ledgerViews'
import { ErrorNote, Field, FormPanel, QuietNote } from './parts'

interface Props {
  mutations: QuoteMutations
  onClose: () => void
  onSaved: (saved: FxQuote) => void
}

export function FxQuoteForm({ mutations, onClose, onSaved }: Readonly<Props>) {
  const formId = useId()
  const { form, record } = mutations
  const [values, setValues] = useState<QuoteValues>(() => ({ base: 'USD', quote: FUNCTIONAL_CURRENCY, rate: '', effectiveDate: orgTodayIso(), source: '' }))
  const set = (change: Partial<QuoteValues>) => setValues((v) => ({ ...v, ...change }))
  const latest = useLatestQuote(values.base, values.quote)
  const notice = latest.data === undefined ? null : quoteNotice(values.rate, values.effectiveDate, latest.data)

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    try {
      record(quoteInput(values, orgTodayIso()), onSaved)
    } catch (err) {
      if (!(err instanceof FxRefusedError)) throw err
      form.refuse(err.message)
    }
  }
  const currencySelect = (label: string, field: 'base' | 'quote') => (
    <Field label={label}>
      <Select value={values[field]} onChange={(value) => set({ [field]: value as Currency })}>
        {currencies.map((currency) => (
          <option key={currency} value={currency}>
            {currency}
          </option>
        ))}
      </Select>
    </Field>
  )

  return (
    <FormPanel
      id={formId}
      title="New exchange rate"
      subtitle="Money is valued with the latest rate in use, for up to 3 days after its date."
      submitLabel="Save"
      form={form}
      blocked={false}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <fieldset disabled={form.busy} className="space-y-4">
          <div className="grid grid-cols-2 gap-4">
            {currencySelect('One unit of', 'base')}
            {currencySelect('Buys', 'quote')}
          </div>
          <Field label="Rate" hint={`How much ${values.quote} one ${values.base} buys, such as 129.50.`}>
            <input className={inputClass} inputMode="decimal" autoComplete="off" value={values.rate} onChange={(e) => set({ rate: e.target.value })} />
          </Field>
          {notice && <QuietNote>{notice}</QuietNote>}
          <Field label="Day it was published for">
            <DateField value={values.effectiveDate} onChange={(effectiveDate) => set({ effectiveDate })} disabled={form.busy} label="Day it was published for" />
          </Field>
          <Field label="Where it was published" hint={`Such as Central Bank of Kenya. ${NO_NAMES}`}>
            <input className={inputClass} value={values.source} maxLength={MAX_QUOTE_SOURCE} onChange={(e) => set({ source: e.target.value })} />
          </Field>
        </fieldset>
      </form>
    </FormPanel>
  )
}
