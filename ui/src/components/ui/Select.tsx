import {
  Children,
  Fragment,
  isValidElement,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
} from 'react'
import { Check, ChevronDown, Plus, Search } from 'lucide-react'
import { inputClass } from '@/lib/formStyles'
import { Popover } from './Popover'

// A searchable select on the shared Popover. It reads ordinary <option> children, so a native
// <select> becomes a <Select> by renaming it and taking the value in onChange instead of
// the event. An <option value="" disabled> is the placeholder.

interface Item {
  value: string
  label: ReactNode
  text: string
  disabled: boolean
}

type OptionProps = { value?: string | number; disabled?: boolean; children?: ReactNode }

const textOf = (node: ReactNode): string => {
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children)
  return ''
}

/** The <option> children, through arrays, fragments and conditionals. */
function readOptions(children: ReactNode): { items: Item[]; placeholder?: ReactNode } {
  const items: Item[] = []
  let placeholder: ReactNode
  const visit = (nodes: ReactNode) =>
    Children.forEach(nodes, (child) => {
      if (!isValidElement(child)) return
      if (child.type === Fragment) {
        visit((child as ReactElement<{ children?: ReactNode }>).props.children)
        return
      }
      if (child.type !== 'option') return
      const { value, disabled = false, children: label } = (child as ReactElement<OptionProps>).props
      const text = textOf(label)
      const v = value === undefined ? text : String(value)
      if (v === '' && disabled) placeholder = label
      else items.push({ value: v, label, text, disabled })
    })
  visit(children)
  return { items, placeholder }
}

interface SelectProps {
  /** controlled use: value and onChange */
  value?: string | number
  /** uncontrolled use, read from the form by name */
  defaultValue?: string | number
  onChange?: (value: string) => void
  name?: string
  id?: string
  disabled?: boolean
  required?: boolean
  'aria-label'?: string
  /** shown when nothing is chosen, if no <option value="" disabled> gives one */
  placeholder?: string
  /** a search box at the top of the list; on by default for lists longer than 7 */
  searchable?: boolean
  /** Adds a dashed "Create '…'" row when the typed text matches no option, and always shows the
   * search box. The caller adds the item in place and selects it; returning a message instead
   * shows it in the list, which stays open. */
  onCreate?: (label: string) => string | null | void
  /** the Create row's wording, such as (typed) => <>Add “{typed}” as a team member</> */
  createLabel?: (typed: string) => ReactNode
  /** extra classes for the field, such as a top margin */
  className?: string
  children: ReactNode
}

export function Select({
  value,
  defaultValue = '',
  onChange,
  name,
  id,
  disabled,
  required,
  'aria-label': ariaLabel,
  placeholder: placeholderText,
  searchable,
  onCreate,
  createLabel,
  className = '',
  children,
}: Readonly<SelectProps>) {
  const { items, placeholder: placeholderOption } = readOptions(children)
  const [own, setOwn] = useState(String(defaultValue))
  const current = value === undefined ? own : String(value)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const listId = useId()
  const withSearch = !!onCreate || (searchable ?? items.length > 7)

  const shown = withSearch && query ? items.filter((i) => i.text.toLowerCase().includes(query.trim().toLowerCase())) : items
  const chosen = items.find((i) => i.value === current)
  const typed = query.trim()
  const canCreate = !!onCreate && typed !== '' && !items.some((i) => [i.text, i.value].some((t) => t.toLowerCase() === typed.toLowerCase()))
  const [createProblem, setCreateProblem] = useState<string | null>(null)
  const create = () => {
    if (!canCreate) return
    const problem = onCreate(typed)
    if (problem) setCreateProblem(problem)
    else close()
  }
  const placeholder = placeholderOption ?? placeholderText ?? 'Select…'

  const openList = () => {
    setQuery('')
    const at = items.findIndex((i) => i.value === current)
    setActive(Math.max(0, at))
    setOpen(true)
    // The list mounts on this render; focus it (or its search box) once it is there.
    requestAnimationFrame(() => {
      const target = list.current?.querySelector<HTMLElement>('[data-select-search]') ?? list.current
      target?.focus()
      list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: 'nearest' })
    })
  }

  const close = (refocus = true) => {
    setOpen(false)
    if (refocus) trigger.current?.focus()
  }

  const pick = (item: Item) => {
    if (item.disabled) return
    setOwn(item.value)
    if (item.value !== current) onChange?.(item.value)
    close()
  }

  const moveTo = (index: number) => {
    const next = Math.max(0, Math.min(shown.length - 1, index))
    setActive(next)
    list.current?.querySelector(`[data-index="${next}"]`)?.scrollIntoView({ block: 'nearest' })
  }

  // Keys while the list is open: arrows, Home/End, Enter picks, Escape closes only the list
  // (not a dialog around it), Tab closes and moves on, and without a search box a letter
  // jumps to the next option starting with it.
  const onListKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const moves: Record<string, number> = { ArrowDown: active + 1, ArrowUp: active - 1, Home: 0, End: shown.length - 1 }
    if (e.key in moves) {
      e.preventDefault()
      moveTo(moves[e.key])
    } else if (e.key === 'Enter') {
      e.preventDefault()
      if (shown[active]) pick(shown[active])
      else create()
    } else if (e.key === 'Escape') {
      e.stopPropagation()
      close()
    } else if (e.key === 'Tab') {
      close(false)
    } else if (!withSearch && e.key.length === 1) {
      const letter = e.key.toLowerCase()
      const order = [...shown.slice(active + 1), ...shown.slice(0, active + 1)]
      const hit = order.find((i) => i.text.toLowerCase().startsWith(letter))
      if (hit) moveTo(shown.indexOf(hit))
    }
  }

  const activeId = shown[active] ? `${listId}-${active}` : undefined

  return (
    <Popover
      open={open}
      onClose={() => setOpen(false)}
      label={ariaLabel ?? 'Options'}
      align="left"
      ariaOnTrigger={false}
      className="right-0 min-w-40 p-1.5"
      trigger={
        <>
          <button
            ref={trigger}
            id={id}
            type="button"
            disabled={disabled}
            aria-label={ariaLabel ? `${ariaLabel}: ${chosen ? chosen.text : textOf(placeholder)}` : undefined}
            aria-haspopup="listbox"
            aria-expanded={open}
            aria-required={required || undefined}
            onClick={() => (open ? close() : openList())}
            onKeyDown={(e) => {
              if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !open) {
                e.preventDefault()
                openList()
              }
            }}
            className={`${inputClass} flex items-center justify-between gap-2 text-left ${className}`}
          >
            <span className={`truncate ${chosen ? '' : 'text-ink-soft'}`}>{chosen ? chosen.label : placeholder}</span>
            <ChevronDown className={`size-4 shrink-0 text-ink-soft transition-transform ${open ? 'rotate-180' : ''}`} />
          </button>
          {name && <input type="hidden" name={name} value={current} />}
        </>
      }
    >
      <div
        ref={list}
        tabIndex={-1}
        onKeyDown={onListKey}
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget) && e.relatedTarget !== trigger.current) setOpen(false)
        }}
        className="outline-none"
      >
        {withSearch && (
          <div className="relative mb-1.5">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-soft" />
            <input
              data-select-search
              aria-label="Filter options"
              aria-controls={listId}
              aria-activedescendant={activeId}
              placeholder={onCreate ? "Filter or type to create…" : "Type to filter…"}
              autoComplete="off"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                setActive(0)
                setCreateProblem(null)
              }}
              className="w-full rounded-lg border border-line py-1.5 pl-8 pr-2.5 text-xs text-ink outline-none placeholder:text-ink-soft focus:border-action"
            />
          </div>
        )}
        <div
          id={listId}
          role="listbox"
          aria-label={ariaLabel}
          aria-activedescendant={withSearch ? undefined : activeId}
          // A click in the list must not reach a <label> around the field: its default action
          // would click the field again and reopen the list.
          onClick={(e) => e.preventDefault()}
          className="max-h-60 overflow-y-auto"
        >
          {shown.map((item, index) => (
            <div
              key={item.value}
              id={`${listId}-${index}`}
              data-index={index}
              role="option"
              aria-selected={item.value === current}
              aria-disabled={item.disabled || undefined}
              onMouseEnter={() => setActive(index)}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(item)}
              className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs transition-colors ${
                index === active ? 'bg-surface-muted text-ink' : 'text-ink'
              } ${item.disabled ? 'cursor-not-allowed opacity-40' : ''}`}
            >
              <span>{item.label}</span>
              {item.value === current && <Check className="size-3.5 shrink-0 text-action" />}
            </div>
          ))}
          {shown.length === 0 && !canCreate && <p className="px-2.5 py-1.5 text-xs text-ink-soft">No matches</p>}
        </div>
        {canCreate && (
          <button
            type="button"
            onMouseDown={(e) => e.preventDefault()}
            onClick={(e) => {
              e.preventDefault()
              create()
            }}
            className="mt-1 flex w-full items-center gap-1.5 rounded-lg border border-dashed border-action/30 bg-action/5 px-2.5 py-1.5 text-left text-xs font-medium text-action hover:bg-action/10"
          >
            <Plus className="size-3.5 shrink-0" />
            {createLabel ? createLabel(typed) : <>Create &ldquo;{typed}&rdquo;</>}
          </button>
        )}
        {createProblem && (
          <p role="alert" className="mt-1 px-1 text-[11px] text-danger">
            {createProblem}
          </p>
        )}
      </div>
    </Popover>
  )
}
