import { Select } from '@/components/ui/Select'

interface Props<T extends string> {
  label: string
  allLabel: string
  value: T | 'all'
  options: readonly T[]
  onChange: (value: T | 'all') => void
  optionLabel?: (value: T) => string
  className?: string
}

export function FilterSelect<T extends string>({ label, allLabel, value, options, onChange, optionLabel, className }: Readonly<Props<T>>) {
  return (
    <label className={className}>
      <span className="sr-only">{label}</span>
      <Select aria-label={label} value={value} onChange={(v) => onChange(v as T | 'all')}>
        <option value="all">{allLabel}</option>
        {value !== 'all' && !options.includes(value) && (
          <option value={value}>{optionLabel ? optionLabel(value) : value}</option>
        )}
        {options.map((option) => (
          <option key={option} value={option}>
            {optionLabel ? optionLabel(option) : option}
          </option>
        ))}
      </Select>
    </label>
  )
}
