import { inputClass } from '@/lib/formStyles'

interface Props<T extends string> {
  label: string
  allLabel: string
  value: T | 'all'
  options: readonly T[]
  onChange: (value: T | 'all') => void
  optionLabel?: (value: T) => string
  className?: string
}

export function FilterSelect<T extends string>({ label, allLabel, value, options, onChange, optionLabel, className }: Props<T>) {
  return (
    <label className={className}>
      <span className="sr-only">{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value as T | 'all')} className={inputClass}>
        <option value="all">{allLabel}</option>
        {options.map((option) => (
          <option key={option} value={option}>
            {optionLabel ? optionLabel(option) : option}
          </option>
        ))}
      </select>
    </label>
  )
}
