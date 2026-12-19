import { Search } from 'lucide-react'
import { inputClass } from '@/lib/formStyles'

interface Props {
  label: string
  value: string
  placeholder: string
  onChange: (value: string) => void
}

export function SearchInput({ label, value, placeholder, onChange }: Props) {
  return (
    <label className="relative flex-1">
      <span className="sr-only">{label}</span>
      <Search className="pointer-events-none absolute left-3.5 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
      <input
        type="search"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder}
        className={`${inputClass} pl-10`}
      />
    </label>
  )
}
