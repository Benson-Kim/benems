import { useId } from 'react'
import { Segmented } from './Segmented'
import { labelClass } from '@/lib/formStyles'
import { formatAmount } from '@/lib/masks'

// An amount and its currency are one value ("KES 45,000.00"), so they share one field: the
// currency pills sit inside the field, before the number. The whole box takes the focus ring
// while typing, or when the pills have keyboard focus (a click on a pill shows none). Use it
// where the currency list is short and fixed (KES / USD); the amount is masked with commas and
// 2 decimals.

interface MoneyFieldProps<C extends string> {
  label: string
  currency: C
  currencies: readonly C[]
  onCurrency: (currency: C) => void
  /** the formatted text, such as "45,000.00" */
  amount: string
  onAmount: (amount: string) => void
  invalid?: boolean
  disabled?: boolean
}

export function MoneyField<C extends string>({
  label,
  currency,
  currencies,
  onCurrency,
  amount,
  onAmount,
  invalid,
  disabled,
}: Readonly<MoneyFieldProps<C>>) {
  const id = useId()
  return (
    <div>
      <div>
        <label htmlFor={id} className={labelClass}>
          {label}
        </label>
      </div>
      <div
        data-invalid={invalid ? 'true' : undefined}
        className="flex h-9 items-center gap-2 rounded-lg border border-line bg-surface pr-3 pl-[3px] transition-[border-color,box-shadow] has-[input:disabled]:bg-surface-muted has-[input:focus]:border-action has-[input:focus]:ring-2 has-[input:focus]:ring-action/15 has-[button:focus-visible]:border-action has-[button:focus-visible]:ring-2 has-[button:focus-visible]:ring-action/15 data-[invalid=true]:border-danger data-[invalid=true]:ring-2 data-[invalid=true]:ring-danger/15"
      >
        <Segmented
          aria-label={`${label}: currency`}
          size="inline"
          value={currency}
          options={currencies}
          onChange={onCurrency}
          disabled={disabled}
        />
        <input
          id={id}
          type="text"
          inputMode="decimal"
          autoComplete="off"
          spellCheck={false}
          disabled={disabled}
          aria-invalid={invalid ? true : undefined}
          value={amount}
          placeholder="0.00"
          onChange={(e) => onAmount(formatAmount(e.target.value))}
          className="min-w-0 flex-1 bg-transparent text-xs text-ink tabular-nums placeholder:text-ink-soft focus:outline-none disabled:cursor-not-allowed disabled:text-ink-soft"
        />
      </div>
    </div>
  )
}
