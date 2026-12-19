import { Link, useLocation } from 'react-router-dom'
import { HeartHandshake, X } from 'lucide-react'
import { primaryNav, secondaryNav, sectionFor, type NavSection } from '@/lib/nav'
import { IconButton } from '@/components/ui/Button'

function NavRow({ section, active, onNavigate }: { section: NavSection; active: boolean; onNavigate?: () => void }) {
  return (
    <Link
      to={section.pages[0].href}
      onClick={onNavigate}
      aria-current={active ? 'true' : undefined}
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
  const content = (
    <div className="flex h-full flex-col bg-surface">
      <div className="flex h-16 shrink-0 items-center justify-between gap-2 border-b border-line px-5">
        <a href="/" className="flex items-center gap-2">
          <span className="flex size-8 items-center justify-center rounded-lg bg-brand-red text-white">
            <HeartHandshake className="size-[18px]" strokeWidth={2.5} />
          </span>
          <span className="text-lg font-bold tracking-tight text-brand-navy">
            Kenya<span className="text-brand-red">HELP</span>
          </span>
        </a>
        <IconButton
          onClick={onClose}
          aria-label="Close menu" size="md" className="lg:hidden"
        >
          <X className="size-5" />
        </IconButton>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4">
        {primaryNav.map((section) => (
          <NavRow key={section.label} section={section} active={section === current} onNavigate={onClose} />
        ))}
      </nav>

      <div className="space-y-1 border-t border-line px-3 py-4">
        {secondaryNav.map((section) => (
          <NavRow key={section.label} section={section} active={section === current} onNavigate={onClose} />
        ))}
      </div>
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
        className={`fixed inset-0 z-40 lg:hidden ${open ? '' : 'pointer-events-none'}`}
        aria-hidden={!open}
      >
        <div
          onClick={onClose}
          className={`absolute inset-0 bg-brand-navy/40 transition-opacity ${
            open ? 'opacity-100' : 'opacity-0'
          }`}
        />
        <div
          className={`absolute inset-y-0 left-0 w-72 max-w-[80vw] shadow-xl transition-transform duration-200 ${
            open ? 'translate-x-0' : '-translate-x-full'
          }`}
        >
          {content}
        </div>
      </div>
    </>
  )
}
