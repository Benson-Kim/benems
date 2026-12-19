import { useRef } from 'react'
import { Search, X } from 'lucide-react'
import { inputClass } from '@/lib/formStyles'

interface Props {
  label: string
  value: string
  placeholder: string
  onChange: (value: string) => void
}

// The clear button fades in once there is text, and puts the caret back in the field.
// The browser's own clear button is hidden (index.css) so only one × shows.
export function SearchInput({ label, value, placeholder, onChange }: Readonly<Props>) {
  const inputRef = useRef<HTMLInputElement>(null)
  const hasText = value.length > 0

  return (
    <div className="relative flex-1">
      <label>
        <span className="sr-only">{label}</span>
        <Search className="pointer-events-none absolute left-3.5 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
        <input
          ref={inputRef}
          type="search"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder={placeholder}
          className={`${inputClass} search-input pl-10 pr-9`}
        />
      </label>
      <button
        type="button"
        aria-label="Clear search"
        tabIndex={hasText ? 0 : -1}
        aria-hidden={!hasText}
        onClick={() => {
          onChange('')
          inputRef.current?.focus()
        }}
        className={`absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-ink-soft transition-all hover:bg-surface-muted hover:text-ink ${
          hasText ? 'scale-100 opacity-100' : 'pointer-events-none scale-75 opacity-0'
        }`}
      >
        <X className="size-3.5" />
      </button>
    </div>
  )
}
