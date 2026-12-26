import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { CalendarDays, Compass, School, Search, Users, X } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { Modal } from '@/components/ui/Modal'
import { isServerApiMode } from '@/lib/apiMode'
import { beneficiaryCode, useBeneficiaries, type BeneficiarySummary } from '@/lib/beneficiaryList'
import { isMission, useEvents } from '@/lib/eventStore'
import { inputClass } from '@/lib/formStyles'
import { primaryNav, secondaryNav } from '@/lib/nav'
import { beneficiariesInSearchScope } from '@/lib/globalSearch'
import { canAccessPage, canAccessSection, isSchoolInActorScope } from '@/lib/permissions'
import { schools } from '@/lib/schoolDirectory'
import { useSignedInUser } from '@/lib/session'
import { useBeneficiarySearch } from '@/lib/useBeneficiarySearch'

interface SearchResult {
  id: string
  group: 'Pages' | 'Beneficiaries' | 'Events' | 'Schools'
  label: string
  subtitle?: string
  href: string
}

const beneficiaryResult = (b: BeneficiarySummary): SearchResult => ({
  id: `ben:${b.id}`,
  group: 'Beneficiaries',
  label: b.name,
  subtitle: `${beneficiaryCode(b)} · ${b.school}`,
  href: `/beneficiaries/${encodeURIComponent(b.id)}`,
})

const groupIcon = {
  Pages: Compass,
  Beneficiaries: Users,
  Events: CalendarDays,
  Schools: School,
} as const

export function GlobalSearchModal({
  open,
  onClose,
}: Readonly<{
  open: boolean
  onClose: () => void
}>) {
  const navigate = useNavigate()
  const user = useSignedInUser()
  const beneficiaryRecords = useBeneficiaries()
  const eventRecords = useEvents()
  const [query, setQuery] = useState('')
  const [activeIndex, setActiveIndex] = useState(0)
  const inputRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLUListElement>(null)
  const listId = useId()

  const [prevOpen, setPrevOpen] = useState(open)
  if (open !== prevOpen) {
    setPrevOpen(open)
    if (open) {
      setQuery('')
      setActiveIndex(0)
    }
  }

  useEffect(() => {
    if (!open) return
    const id = requestAnimationFrame(() => inputRef.current?.focus())
    return () => cancelAnimationFrame(id)
  }, [open])

  const allResults = useMemo<SearchResult[]>(() => {
    if (!open) return []
    const pages: SearchResult[] = [...primaryNav, ...secondaryNav].flatMap((section) =>
      section.pages
        .filter((p) => canAccessPage(user, section.label, p.href))
        .map((p) => ({
          id: `page:${p.href}`,
          group: 'Pages' as const,
          label: p.label,
          subtitle: section.label !== p.label ? section.label : undefined,
          href: p.href,
        })),
    )

    const hasOrgScope = user.scope.some((s) => s.kind === 'ORGANIZATION')
    const canSeeMissions = canAccessPage(user, 'Events', '/missions')
    const canSeeEvents = canAccessPage(user, 'Events', '/events')

    const beneficiaries: SearchResult[] = isServerApiMode
      ? []
      : beneficiariesInSearchScope(user, beneficiaryRecords).map(beneficiaryResult)

    const events: SearchResult[] = canAccessSection(user, 'Events') && !isServerApiMode
      ? eventRecords
          .filter((e) => {
            if (e.archivedAt) return false
            if (isMission(e) ? !canSeeMissions : !canSeeEvents) return false
            return hasOrgScope || user.scope.some((s) => s.kind === 'EVENT' && s.eventId.trim() === e.id)
          })
          .map((e) => ({
            id: `ev:${e.id}`,
            group: 'Events' as const,
            label: e.title,
            subtitle: `${e.id} · ${e.type}`,
            href: isMission(e) ? `/missions/${encodeURIComponent(e.id)}` : `/events/${encodeURIComponent(e.id)}`,
          }))
      : []

    const schoolItems: SearchResult[] = canAccessSection(user, 'Schools') && !isServerApiMode
      ? schools.filter((s) => isSchoolInActorScope(user, s.name)).map((s) => ({
          id: `school:${s.name}`,
          group: 'Schools' as const,
          label: s.name,
          subtitle: `${s.category} · ${s.county}`,
          href: '/schools',
        }))
      : []

    return [...pages, ...beneficiaries, ...events, ...schoolItems]
  }, [open, user, beneficiaryRecords, eventRecords])

  const found = useBeneficiarySearch(open && canAccessSection(user, 'Beneficiaries') ? query : '')
  const results = useMemo(() => {
    const term = query.trim().toLowerCase()
    if (!term) return allResults.slice(0, 12)
    const local = allResults.filter((r) => `${r.label} ${r.subtitle ?? ''} ${r.group}`.toLowerCase().includes(term))
    return [...local, ...found.matches.map(beneficiaryResult)].slice(0, 16)
  }, [allResults, query, found.matches])

  const safeActiveIndex = results.length === 0 ? -1 : Math.min(activeIndex, results.length - 1)
  const activeOptionId = safeActiveIndex >= 0 ? `${listId}-${safeActiveIndex}` : undefined

  useEffect(() => {
    if (!open || safeActiveIndex < 0) return
    listRef.current?.querySelector(`[data-result-index="${safeActiveIndex}"]`)?.scrollIntoView?.({ block: 'nearest' })
  }, [open, safeActiveIndex])

  const go = (result: SearchResult) => {
    onClose()
    void navigate(result.href)
  }

  return (
    <Modal open={open} onClose={onClose} title="Quick search" size="md">
      <div className="space-y-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-soft" aria-hidden="true" />
          <input
            ref={inputRef}
            type="search"
            role="combobox"
            autoComplete="off"
            spellCheck={false}
            maxLength={120}
            aria-label="Search pages, beneficiaries, events, and schools"
            aria-expanded={results.length > 0}
            aria-controls={results.length > 0 ? listId : undefined}
            aria-activedescendant={activeOptionId}
            aria-autocomplete="list"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value)
              setActiveIndex(0)
            }}
            onKeyDown={(e) => {
              if (e.key === 'Escape' && query.length > 0) {
                e.preventDefault()
                e.stopPropagation()
                e.nativeEvent.stopPropagation()
                setQuery('')
                setActiveIndex(0)
              } else if (e.key === 'ArrowDown') {
                e.preventDefault()
                if (results.length > 0) setActiveIndex(Math.min(results.length - 1, Math.max(0, safeActiveIndex) + 1))
              } else if (e.key === 'ArrowUp') {
                e.preventDefault()
                if (results.length > 0) setActiveIndex(Math.max(0, safeActiveIndex - 1))
              } else if (e.key === 'Enter' && safeActiveIndex >= 0 && results[safeActiveIndex]) {
                e.preventDefault()
                go(results[safeActiveIndex])
              }
            }}
            placeholder="Jump to a page, beneficiary, event, or school..."
            className={`${inputClass} search-input pl-9 pr-9`}
          />
          {query.length > 0 && (
            <button
              type="button"
              aria-label="Clear search"
              onClick={() => {
                setQuery('')
                setActiveIndex(0)
                inputRef.current?.focus()
              }}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-ink-soft hover:bg-surface-muted hover:text-ink"
            >
              <X className="size-3.5" aria-hidden="true" />
            </button>
          )}
        </div>

        {results.length === 0 ? (
          <p role="status" className="py-6 text-center text-sm text-ink-soft">
            {found.searching ? 'Searching…' : found.error ? 'Beneficiaries could not be searched. Try again.' : <>No matches for &ldquo;{query}&rdquo;.</>}
          </p>
        ) : (
          <ul ref={listRef} id={listId} role="listbox" aria-label="Search results" className="max-h-72 space-y-1 overflow-y-auto">
            {results.map((r, index) => {
              const Icon = groupIcon[r.group]
              const active = index === safeActiveIndex
              return (
                <li key={r.id} role="none" data-result-index={index}>
                  <button
                    id={`${listId}-${index}`}
                    type="button"
                    role="option"
                    aria-selected={active}
                    onMouseEnter={() => setActiveIndex(index)}
                    onClick={() => go(r)}
                    className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm ${
                      active ? 'bg-surface-muted text-ink' : 'text-ink hover:bg-surface-muted/60'
                    }`}
                  >
                    <Icon className="size-4 shrink-0 text-ink-soft" aria-hidden="true" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{r.label}</span>
                      {r.subtitle && <span className="block truncate text-xs text-ink-soft">{r.subtitle}</span>}
                    </span>
                    <span className="shrink-0 text-[11px] uppercase tracking-wide text-ink-soft">{r.group}</span>
                  </button>
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </Modal>
  )
}
