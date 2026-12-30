import {
  Children,
  Fragment,
  isValidElement,
  useEffect,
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
  key: string
  value: string
  label: ReactNode
  text: string
  disabled: boolean
}

type OptionProps = { value?: string | number; label?: string; disabled?: boolean; children?: ReactNode }
type OptGroupProps = { disabled?: boolean; children?: ReactNode }

const textOf = (node: ReactNode): string => {
  if (typeof node === 'string' || typeof node === 'number' || typeof node === 'bigint') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  if (isValidElement<{ children?: ReactNode }>(node)) return textOf(node.props.children)
  if (typeof node === 'object' && node !== null && typeof (node as { [Symbol.iterator]?: unknown })[Symbol.iterator] === 'function') {
    return Array.from(node as Iterable<ReactNode>, textOf).join('')
  }
  return ''
}

/** The <option> children, through arrays, fragments, optgroups and conditionals. */
function readOptions(children: ReactNode): { items: Item[]; placeholder?: ReactNode } {
  const items: Item[] = []
  const seenValues = new Map<string, number>()
  let placeholder: ReactNode
  const visit = (nodes: ReactNode, groupDisabled = false) =>
    Children.forEach(nodes, (child) => {
      if (!isValidElement(child)) return
      if (child.type === Fragment) {
        visit((child as ReactElement<{ children?: ReactNode }>).props.children, groupDisabled)
        return
      }
      if (child.type === 'optgroup') {
        const { disabled = false, children: groupChildren } = (child as ReactElement<OptGroupProps>).props
        visit(groupChildren, groupDisabled || Boolean(disabled))
        return
      }
      if (child.type !== 'option') return
      const { value, label: optionLabel, disabled = false, children: optionChildren } = (child as ReactElement<OptionProps>).props
      const label = optionChildren ?? optionLabel
      const isDisabled = groupDisabled || Boolean(disabled)
      const text = textOf(label)
      const v = value === undefined ? text : String(value)
      if (!groupDisabled && v === '' && Boolean(disabled)) placeholder = label
      else {
        const count = seenValues.get(v) ?? 0
        seenValues.set(v, count + 1)
        items.push({ key: `${count}:${v}`, value: v, label, text, disabled: isDisabled })
      }
    })
  visit(children)
  return { items, placeholder }
}

function findEnabledIndex(list: readonly Item[], start: number, step: 1 | -1): number {
  for (let i = start; i >= 0 && i < list.length; i += step) {
    if (!list[i].disabled) return i
  }
  return -1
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
  const [own, setOwn] = useState(() => (defaultValue === undefined ? '' : String(defaultValue)))
  const current = value === undefined ? own : String(value)
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [createProblem, setCreateProblem] = useState<string | null>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const listId = useId()
  if (disabled && open) {
    setOpen(false)
    setQuery('')
    setCreateProblem(null)
  }
  useEffect(() => {
    if (!open) return
    // The list mounts on this render; focus it (or its search box) once it is there.
    const id = requestAnimationFrame(() => {
      const target = list.current?.querySelector<HTMLElement>('[data-select-search]') ?? list.current
      target?.focus()
      list.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest' })
    })
    return () => cancelAnimationFrame(id)
  }, [open])
  const withSearch = !!onCreate || (searchable ?? items.length > 7)

  const shown = withSearch && query ? items.filter((i) => i.text.toLowerCase().includes(query.trim().toLowerCase())) : items
  const chosen = items.find((i) => i.value === current)
  const typed = query.trim()
  const canCreate = !!onCreate && typed !== '' && !items.some((i) => [i.text, i.value].some((t) => t.toLowerCase() === typed.toLowerCase()))
  const create = () => {
    if (disabled || !canCreate) return
    const problem = onCreate(typed)
    if (problem) setCreateProblem(problem)
    else close()
  }
  const placeholder = placeholderOption ?? placeholderText ?? 'Select…'

  const openList = () => {
    if (disabled) return
    setQuery('')
    setCreateProblem(null)
    const at = items.findIndex((i) => i.value === current && !i.disabled)
    const firstEnabled = findEnabledIndex(items, 0, 1)
    setActive(at >= 0 ? at : Math.max(0, firstEnabled))
    setOpen(true)
  }

  const close = (refocus = true) => {
    setOpen(false)
    setQuery('')
    setCreateProblem(null)
    if (refocus) trigger.current?.focus()
  }

  const pick = (item: Item) => {
    if (disabled || item.disabled) return
    setOwn(item.value)
    if (item.value !== current) onChange?.(item.value)
    close()
  }

  const moveTo = (index: number) => {
    if (index < 0 || index >= shown.length) return
    setActive(index)
    list.current?.querySelector(`[data-index="${index}"]`)?.scrollIntoView({ block: 'nearest' })
  }

  // Keys while the list is open: arrows, Home/End, Enter picks, Escape closes only the list
  // (not a dialog around it), Tab closes and moves on, and without a search box a letter
  // jumps to the next option starting with it.
  const firstEnabledShown = findEnabledIndex(shown, 0, 1)
  const safeActive =
    shown.length === 0
      ? -1
      : active >= 0 && active < shown.length && !shown[active].disabled
        ? active
        : firstEnabledShown

  const onListKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const inSearch = e.target instanceof HTMLInputElement
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      const next = findEnabledIndex(shown, safeActive + 1, 1)
      if (next >= 0) moveTo(next)
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      const next = findEnabledIndex(shown, (safeActive < 0 ? shown.length : safeActive) - 1, -1)
      if (next >= 0) moveTo(next)
    } else if (!inSearch && e.key === 'Home') {
      e.preventDefault()
      const next = findEnabledIndex(shown, 0, 1)
      if (next >= 0) moveTo(next)
    } else if (!inSearch && e.key === 'End') {
      e.preventDefault()
      const next = findEnabledIndex(shown, shown.length - 1, -1)
      if (next >= 0) moveTo(next)
    } else if (e.key === 'Enter' || (!inSearch && e.key === ' ')) {
      e.preventDefault()
      if (safeActive >= 0 && shown[safeActive]) pick(shown[safeActive])
      else if (e.key === 'Enter') create()
    } else if (e.key === 'Escape') {
      e.preventDefault()
      e.stopPropagation()
      e.nativeEvent.stopPropagation()
      close()
    } else if (e.key === 'Tab') {
      close(false)
    } else if (!withSearch && e.key.length === 1 && /\S/.test(e.key) && !e.ctrlKey && !e.metaKey && !e.altKey) {
      const letter = e.key.toLowerCase()
      const order = [...shown.slice(safeActive + 1), ...shown.slice(0, safeActive + 1)]
      const hit = order.find((i) => !i.disabled && i.text.toLowerCase().startsWith(letter))
      if (hit) moveTo(shown.indexOf(hit))
    }
  }

  const activeId = safeActive >= 0 && shown[safeActive] ? `${listId}-${safeActive}` : undefined

  return (
    <Popover
      open={open}
      onClose={() => close(false)}
      label={ariaLabel ?? 'Options'}
      align="left"
      ariaOnTrigger={false}
      fitsRoom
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
            aria-controls={open ? listId : undefined}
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
            <ChevronDown aria-hidden="true" className={`size-4 shrink-0 text-ink-soft transition-transform ${open ? 'rotate-180' : ''}`} />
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
        // The panel's own padding and border take 14 pixels of the room
        className="flex max-h-[calc(var(--popover-room,100vh)-14px)] flex-col outline-none"
      >
        {withSearch && (
          <div className="relative mb-1.5 shrink-0">
            <Search aria-hidden="true" className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-soft" />
            <input
              data-select-search
              aria-label="Filter options"
              aria-controls={listId}
              aria-activedescendant={activeId}
              aria-invalid={createProblem ? true : undefined}
              aria-describedby={createProblem ? `${listId}-error` : undefined}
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
          // A click in the list must not reach a <label> around the field, and dragging the
          // scrollbar must not blur the search input and close the list.
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) e.preventDefault()
          }}
          onClick={(e) => e.preventDefault()}
          className="max-h-60 min-h-0 overflow-y-auto"
        >
          {shown.map((item, index) => (
            <div
              key={item.key}
              id={`${listId}-${index}`}
              data-index={index}
              role="option"
              aria-selected={item.value === current}
              aria-disabled={item.disabled || undefined}
              onMouseEnter={() => {
                if (!item.disabled) setActive(index)
              }}
              onMouseDown={(e) => e.preventDefault()}
              onClick={() => pick(item)}
              className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-xs transition-colors ${
                index === safeActive ? 'bg-surface-muted text-ink' : 'text-ink'
              } ${item.disabled ? 'cursor-not-allowed opacity-40' : ''}`}
            >
              <span>{item.label}</span>
              {item.value === current && <Check aria-hidden="true" className="size-3.5 shrink-0 text-action" />}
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
            className="mt-1 flex w-full shrink-0 items-center gap-1.5 rounded-lg border border-dashed border-action/30 bg-action/5 px-2.5 py-1.5 text-left text-xs font-medium text-action hover:bg-action/10"
          >
            <Plus aria-hidden="true" className="size-3.5 shrink-0" />
            {createLabel ? createLabel(typed) : <>Create &ldquo;{typed}&rdquo;</>}
          </button>
        )}
        {createProblem && (
          <p id={`${listId}-error`} role="alert" className="mt-1 px-1 text-[0.6875rem] text-danger">
            {createProblem}
          </p>
        )}
      </div>
    </Popover>
  )
}
