import { useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { findNavPage } from '@/lib/nav'
import { canAccessPage } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useSlidingPill } from '@/lib/useSlidingPill'

export function SectionTabs() {
  const match = findNavPage(useLocation().pathname)
  const user = useSignedInUser()
  const canViewCurrent = Boolean(match && canAccessPage(user, match.section.label, match.page.href))
  const activeHref = canViewCurrent ? match?.page.href : undefined
  const visiblePages = canViewCurrent && match
    ? match.section.pages.filter((page) => canAccessPage(user, match.section.label, page.href))
    : []
  const { containerRef, registerItem, scrollItemIntoView, markerStyle, markerClass } = useSlidingPill<HTMLElement>(activeHref)

  useEffect(() => {
    if (!activeHref || visiblePages.length < 2) return
    scrollItemIntoView(activeHref)
  }, [activeHref, visiblePages.length, scrollItemIntoView])

  if (!canViewCurrent || !match || visiblePages.length < 2) return null
  const { section } = match

  return (
    <nav
      key={section.label}
      ref={containerRef}
      aria-label={`${section.label} pages`}
      className="relative mb-4 overflow-x-auto shadow-[inset_0_-1px_0_var(--color-line)] sm:mb-6"
    >
      <ul className="flex min-w-max gap-1">
        {visiblePages.map((page) => {
          const isActive = page.href === activeHref
          return (
            <li key={page.href}>
              <Link
                ref={registerItem(page.href)}
                to={page.href}
                aria-current={isActive ? 'page' : undefined}
                className={[
                  'block whitespace-nowrap rounded-t-md border-b-2 border-transparent px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-action/50',
                  isActive ? 'text-action' : 'text-ink-soft hover:border-line hover:text-ink',
                ].join(' ')}
              >
                {page.label}
              </Link>
            </li>
          )
        })}
      </ul>
      <span
        aria-hidden="true"
        className={`${markerClass} pointer-events-none absolute bottom-0 left-0 h-0.5 rounded-full bg-action`}
        style={markerStyle}
      />
    </nav>
  )
}
