import { useEffect, useEffectEvent, useRef } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { HeartHandshake, X } from 'lucide-react'
import { primaryNav, secondaryNav, sectionFor, type NavSection } from '@/lib/nav'
import { canAccessPage, canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { IconButton } from '@/components/ui/Button'
import { useDialog } from '@/components/ui/useDialog'

function NavRow({ section, href, active, onNavigate }: { section: NavSection; href: string; active: boolean; onNavigate?: () => void }) {
  const row = useRef<HTMLAnchorElement>(null)
  useEffect(() => {
    const list = row.current?.closest('nav')
    if (!active || !row.current || !list) return
    // Only the list moves: scrolling the row itself into view could also push the page sideways
    const place = row.current.getBoundingClientRect()
    const seen = list.getBoundingClientRect()
    if (place.top < seen.top) list.scrollTop -= seen.top - place.top
    else if (place.bottom > seen.bottom) list.scrollTop += place.bottom - seen.bottom
  }, [active])
  return (
    <Link
      ref={row}
      to={href}
      onClick={onNavigate}
      aria-current={active ? 'page' : undefined}
      className={[
        'flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors',
        active ? 'bg-action/10 text-action' : 'text-ink-soft hover:bg-surface-muted hover:text-ink',
      ].join(' ')}
    >
      <section.icon className="size-[18px] shrink-0" strokeWidth={2} />
      {section.label}
    </Link>
  )
}

interface SidebarProps {
  open: boolean
  onClose: () => void
}

export function Sidebar({ open, onClose }: SidebarProps) {
  const current = sectionFor(useLocation().pathname)
  const user = useSignedInUser()

  const withLanding = (sections: readonly NavSection[]) =>
    sections.flatMap((section) => {
      if (!canAccessSection(user, section.label)) return []
      const landing = section.pages.find((p) => canAccessPage(user, section.label, p.href))
      return landing ? [{ section, href: landing.href }] : []
    })

  const visiblePrimary = withLanding(primaryNav)
  const visibleSecondary = withLanding(secondaryNav)
  const homeHref = visiblePrimary[0]?.href ?? visibleSecondary[0]?.href ?? '/login'
  const { dialogRef } = useDialog(open, onClose)

  const onCloseEvent = useEffectEvent(onClose)

  // Close the mobile off-canvas drawer automatically if the viewport expands to desktop (lg: 1024px)
  // so focus-trap / Escape handling never lingers while the drawer is CSS-hidden.
  useEffect(() => {
    if (!open || typeof window.matchMedia !== 'function') return
    const mq = window.matchMedia('(min-width: 1024px)')
    if (mq.matches) {
      onCloseEvent()
      return
    }
    const onChange = (e: MediaQueryListEvent) => {
      if (e.matches) onCloseEvent()
    }
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [open])

  const content = (
    <div className="flex h-full flex-col bg-surface">
      <div className="flex h-16 shrink-0 items-center justify-between gap-2 border-b border-line px-5">
        <Link to={homeHref} onClick={onClose} className="flex items-center gap-2">
          <span className="flex size-8 items-center justify-center rounded-lg bg-brand-red text-white">
            <HeartHandshake className="size-[18px]" strokeWidth={2.5} />
          </span>
          <span className="text-lg font-bold tracking-tight text-brand-navy">
            Kenya<span className="text-brand-red">HELP</span>
          </span>
        </Link>
        <IconButton
          onClick={onClose}
          aria-label="Close menu" size="md" className="lg:hidden"
        >
          <X className="size-5" />
        </IconButton>
      </div>

      <nav aria-label="Primary navigation" className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        {visiblePrimary.map(({ section, href }) => (
          <NavRow key={section.label} section={section} href={href} active={section === current} onNavigate={onClose} />
        ))}
      </nav>

      {visibleSecondary.length > 0 && (
        <nav aria-label="Secondary navigation" className="space-y-1 border-t border-line px-3 py-4">
          {visibleSecondary.map(({ section, href }) => (
            <NavRow key={section.label} section={section} href={href} active={section === current} onNavigate={onClose} />
          ))}
        </nav>
      )}
    </div>
  )

  return (
    <>
      {/* Desktop */}
      <aside className="hidden w-64 shrink-0 border-r border-line lg:block">
        {content}
      </aside>

      {/* Mobile off-canvas */}
      <div
        inert={!open}
        className={`fixed inset-0 z-40 lg:hidden ${open ? '' : 'pointer-events-none'}`}
        aria-hidden={!open}
      >
        <div
          aria-hidden="true"
          onClick={onClose}
          className={`absolute inset-0 bg-brand-navy/40 transition-opacity ${
            open ? 'opacity-100' : 'opacity-0'
          }`}
        />
        <div
          ref={dialogRef}
          role="dialog"
          aria-modal="true"
          aria-label="Navigation menu"
          tabIndex={-1}
          className={`absolute inset-y-0 left-0 w-72 max-w-[80vw] shadow-xl outline-none transition-transform duration-200 ${
            open ? 'translate-x-0' : '-translate-x-full'
          }`}
        >
          {content}
        </div>
      </div>
    </>
  )
}
