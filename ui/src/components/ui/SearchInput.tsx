import { useRef } from 'react'
import { Search, X } from 'lucide-react'
import { inputClass } from '@/lib/formStyles'

interface Props {
  id?: string
  label?: string
  value: string
  placeholder: string
  onChange: (value: string) => void
  /** For a search that runs only when asked for. Enter then never saves the form around it. */
  onEnter?: () => void
  disabled?: boolean
  maxLength?: number
  className?: string
}

// The clear button fades in once there is text, and puts the caret back in the field.
// The browser's own clear button is hidden (index.css) so only one × shows.
export function SearchInput({
  id,
  label,
  value,
  placeholder,
  onChange,
  onEnter,
  disabled,
  maxLength = 120,
  className = '',
}: Readonly<Props>) {
  const inputRef = useRef<HTMLInputElement>(null)
  const hasText = value.length > 0

  const input = (
    <>
      <Search className="pointer-events-none absolute left-3.5 top-1/2 size-4 -translate-y-1/2 text-ink-soft" aria-hidden="true" />
      <input
        ref={inputRef}
        id={id}
        type="search"
        autoComplete="off"
        spellCheck={false}
        maxLength={maxLength}
        disabled={disabled}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && onEnter) {
            e.preventDefault()
            onEnter()
          }
          if (e.key === 'Escape' && hasText && !disabled) {
            e.preventDefault()
            e.stopPropagation()
            e.nativeEvent.stopPropagation()
            onChange('')
          }
        }}
        placeholder={placeholder}
        className={`${inputClass} search-input pl-10 pr-9`}
      />
    </>
  )

  return (
    <div className={`relative flex-1 ${className}`}>
      {label ? (
        <label>
          <span className="sr-only">{label}</span>
          {input}
        </label>
      ) : (
        input
      )}
      <button
        type="button"
        aria-label="Clear search"
        disabled={!hasText || disabled}
        tabIndex={hasText && !disabled ? 0 : -1}
        aria-hidden={!hasText || disabled}
        onClick={() => {
          onChange('')
          inputRef.current?.focus()
        }}
        className={`absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-ink-soft transition-all hover:bg-surface-muted hover:text-ink ${
          hasText && !disabled ? 'scale-100 opacity-100' : 'pointer-events-none scale-75 opacity-0'
        }`}
      >
        <X className="size-3.5" aria-hidden="true" />
      </button>
    </div>
  )
}
