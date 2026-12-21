import { useId, useRef, useState, type KeyboardEvent } from 'react'
import { Check, X } from 'lucide-react'
import { Popover } from './Popover'
import { labelClass } from '@/lib/formStyles'

// Several choices from a known list, as a tag bar: the chosen items sit in the
// field as chips (× removes one), and typing in the field filters the list under it on the shared
// Popover. A click or Enter adds or removes the highlighted item and the list stays open, so
// several can be picked in a row. Backspace in an empty field removes the last chip; Escape
// closes only the list (not a side panel around it); Tab closes it and moves on.
//
// The label is its own <label for> the text box, not a wrapper: a wrapping label would re-click
// the field when a chip's × is pressed.

export interface MultiOption {
  value: string
  label: string
}

interface MultiSelectProps {
  label: string
  values: readonly string[]
  options: readonly MultiOption[]
  onChange: (values: string[]) => void
  placeholder?: string
  /** said when nothing matches the typed text */
  emptyText?: string
}

export function MultiSelect({ label, values, options, onChange, placeholder = 'Type to add…', emptyText = 'No matches' }: Readonly<MultiSelectProps>) {
  const id = useId()
  const listId = `${id}-list`
  const input = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)

  const nameOf = (value: string) => options.find((o) => o.value === value)?.label ?? value
  const typed = query.trim().toLowerCase()
  const shown = typed ? options.filter((o) => o.label.toLowerCase().includes(typed)) : options
  const at = Math.min(active, Math.max(0, shown.length - 1))

  const toggle = (value: string) => {
    onChange(values.includes(value) ? values.filter((v) => v !== value) : [...values, value])
    setQuery('')
    input.current?.focus()
  }

  const moveTo = (index: number) => {
    setOpen(true)
    const next = Math.max(0, Math.min(shown.length - 1, index))
    setActive(next)
    document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: 'nearest' })
  }

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    const moves: Record<string, number> = { ArrowDown: at + 1, ArrowUp: at - 1 }
    if (e.key in moves) {
      e.preventDefault()
      moveTo(open ? moves[e.key] : at)
    } else if (e.key === 'Enter') {
      // Enter never submits the form around it from here.
      e.preventDefault()
      if (open && shown[at]) toggle(shown[at].value)
      else setOpen(true)
    } else if (e.key === 'Escape' && open) {
      e.stopPropagation()
      setOpen(false)
    } else if (e.key === 'Backspace' && query === '' && values.length > 0) {
      onChange(values.slice(0, -1))
    } else if (e.key === 'Tab') {
      setOpen(false)
    }
  }

  const activeId = open && shown[at] ? `${listId}-${at}` : undefined

  return (
    <div>
      <div>
        <label htmlFor={id} className={labelClass}>
          {label}
        </label>
      </div>
      <Popover
        open={open}
        onClose={() => setOpen(false)}
        label={label}
        align="left"
        ariaOnTrigger={false}
        className="right-0 min-w-40 p-1.5"
        trigger={
          // Clicking anywhere in the field puts the caret in its text box.
          <div
            onClick={() => input.current?.focus()}
            className="flex min-h-9 w-full cursor-text flex-wrap items-center gap-1.5 rounded-lg border border-line bg-surface px-2 py-[5px] transition-[border-color,box-shadow] has-[input:focus]:border-action has-[input:focus]:ring-2 has-[input:focus]:ring-action/15"
          >
            {values.map((value) => (
              <span
                key={value}
                className="animate-content-in inline-flex items-center gap-1 rounded-full border border-line bg-surface-muted py-0.5 pr-1 pl-2.5 text-[11px] font-medium text-ink"
              >
                {nameOf(value)}
                <button
                  type="button"
                  aria-label={`Remove ${nameOf(value)}`}
                  onClick={(e) => {
                    e.stopPropagation()
                    toggle(value)
                  }}
                  className="rounded-full p-0.5 text-ink-soft outline-none hover:bg-line/60 hover:text-ink focus-visible:bg-line/60 focus-visible:text-ink"
                >
                  <X className="size-3" />
                </button>
              </span>
            ))}
            <input
              ref={input}
              id={id}
              data-popover-return
              role="combobox"
              aria-expanded={open}
              aria-controls={listId}
              aria-activedescendant={activeId}
              aria-autocomplete="list"
              autoComplete="off"
              value={query}
              placeholder={values.length ? '' : placeholder}
              onChange={(e) => {
                setQuery(e.target.value)
                setActive(0)
                setOpen(true)
              }}
              onClick={() => setOpen(true)}
              onKeyDown={onKeyDown}
              onBlur={(e) => {
                if (!e.currentTarget.closest('.relative')?.contains(e.relatedTarget)) setOpen(false)
              }}
              className="min-w-24 flex-1 bg-transparent px-1 text-xs text-ink outline-none placeholder:text-ink-soft"
            />
          </div>
        }
      >
        <div id={listId} role="listbox" aria-label={label} aria-multiselectable="true" className="max-h-60 overflow-y-auto">
          {shown.map((option, index) => {
            const on = values.includes(option.value)
            return (
              <div
                key={option.value}
                id={`${listId}-${index}`}
                role="option"
                aria-selected={on}
                onMouseEnter={() => setActive(index)}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => toggle(option.value)}
                className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs text-ink transition-colors ${
                  index === at ? 'bg-surface-muted' : ''
                }`}
              >
                <span className="truncate">{option.label}</span>
                {on && <Check className="size-3.5 shrink-0 text-action" />}
              </div>
            )
          })}
          {shown.length === 0 && <p className="px-2.5 py-1.5 text-xs text-ink-soft">{emptyText}</p>}
        </div>
      </Popover>
    </div>
  )
}
