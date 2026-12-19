import { NavLink, useLocation } from 'react-router-dom'
import { findNavPage } from '@/lib/nav'

export function SectionTabs() {
  const match = findNavPage(useLocation().pathname)
  if (!match || match.section.pages.length < 2) return null
  const { section } = match

  return (
    <nav aria-label={`${section.label} pages`} className="mb-4 overflow-x-auto border-b border-line sm:mb-6">
      <ul className="flex min-w-max gap-1">
        {section.pages.map((page) => (
          <li key={page.href}>
            <NavLink
              to={page.href}
              end
              className={({ isActive }) =>
                [
                  '-mb-px block whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium transition-colors',
                  isActive
                    ? 'border-brand-red text-brand-red'
                    : 'border-transparent text-ink-soft hover:border-line hover:text-ink',
                ].join(' ')
              }
            >
              {page.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}
