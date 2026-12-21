import { NavLink, useLocation } from 'react-router-dom'
import { findNavPage } from '@/lib/nav'
import { useSlidingPill } from '@/lib/useSlidingPill'

export function SectionTabs() {
  const match = findNavPage(useLocation().pathname)
  const { containerRef, registerItem, markerStyle, markerClass } = useSlidingPill<HTMLElement>(match?.page.href)
  if (!match || match.section.pages.length < 2) return null
  const { section } = match

  return (
    <nav
      ref={containerRef}
      aria-label={`${section.label} pages`}
      className="relative mb-4 overflow-x-auto shadow-[inset_0_-1px_0_var(--color-line)] sm:mb-6"
    >
      <ul className="flex min-w-max gap-1">
        {section.pages.map((page) => (
          <li key={page.href}>
            <NavLink
              ref={registerItem(page.href)}
              to={page.href}
              end
              className={({ isActive }) =>
                [
                  'block whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm font-medium transition-colors',
                  isActive ? 'text-action' : 'text-ink-soft hover:border-line hover:text-ink',
                ].join(' ')
              }
            >
              {page.label}
            </NavLink>
          </li>
        ))}
      </ul>
      <span
        aria-hidden="true"
        className={`${markerClass} pointer-events-none absolute bottom-0 left-0 h-0.5 rounded-full bg-action`}
        style={markerStyle}
      />
    </nav>
  )
}
