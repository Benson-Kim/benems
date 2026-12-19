import { useState } from 'react'
import { Bell, Mail, Menu, Search, ChevronDown } from 'lucide-react'
import { Link } from 'react-router-dom'
import { signedInUser as user } from '@/lib/session'

interface HeaderProps {
  onMenuClick: () => void
}

export function Header({ onMenuClick }: HeaderProps) {
  const [menuOpen, setMenuOpen] = useState(false)

  return (
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-3 border-b border-line bg-surface px-4 sm:px-6">
      <button
        onClick={onMenuClick}
        aria-label="Open menu"
        className="rounded-md p-2 text-ink-soft hover:bg-surface-muted lg:hidden"
      >
        <Menu className="size-5" />
      </button>

      <label className="relative hidden flex-1 max-w-md items-center sm:flex">
        <Search className="pointer-events-none absolute left-3 size-4 text-ink-soft" />
        <input
          type="search"
          placeholder="Search beneficiaries, schools, surveys..."
          className="w-full rounded-lg border border-line bg-surface-muted py-2 pl-9 pr-14 text-sm text-ink placeholder:text-ink-soft focus:border-action focus:bg-surface focus:outline-none"
        />
        <kbd className="absolute right-2.5 hidden rounded border border-line bg-surface px-1.5 py-0.5 text-[11px] font-medium text-ink-soft sm:inline-block">
          Ctrl + K
        </kbd>
      </label>

      <div className="ml-auto flex items-center gap-1 sm:gap-2">
        <button
          aria-label="Search"
          className="rounded-md p-2 text-ink-soft hover:bg-surface-muted sm:hidden"
        >
          <Search className="size-5" />
        </button>

        <button aria-label="Notifications" className="relative rounded-md p-2 text-ink-soft hover:bg-surface-muted">
          <Bell className="size-5" />
          <span className="absolute right-1 top-1 flex size-4 items-center justify-center rounded-full bg-brand-red text-[10px] font-semibold text-white">
            3
          </span>
        </button>

        <button aria-label="Messages" className="relative rounded-md p-2 text-ink-soft hover:bg-surface-muted">
          <Mail className="size-5" />
          <span className="absolute right-1 top-1 flex size-4 items-center justify-center rounded-full bg-action text-[10px] font-semibold text-white">
            2
          </span>
        </button>

        <div className="relative">
          <button
            onClick={() => setMenuOpen((v) => !v)}
            className="flex items-center gap-2 rounded-lg py-1 pl-2 pr-1 hover:bg-surface-muted"
          >
            <span className="flex size-9 items-center justify-center rounded-full bg-brand-navy text-sm font-semibold text-white">
              {user.initials}
            </span>
            <span className="hidden text-left leading-tight sm:block">
              <span className="block text-sm font-semibold text-ink">{user.name}</span>
              <span className="block text-xs text-ink-soft">{user.role}</span>
            </span>
            <ChevronDown className="hidden size-4 text-ink-soft sm:block" />
          </button>

          {menuOpen && (
            <>
              <div className="fixed inset-0 z-10" onClick={() => setMenuOpen(false)} />
              <div className="absolute right-0 z-20 mt-2 w-44 rounded-lg border border-line bg-surface py-1 shadow-lg">
                <a href="#" className="block px-3 py-2 text-sm text-ink hover:bg-surface-muted">Profile</a>
                <Link to="/settings" onClick={() => setMenuOpen(false)} className="block px-3 py-2 text-sm text-ink hover:bg-surface-muted">Settings</Link>
                <a href="#" className="block px-3 py-2 text-sm text-brand-red hover:bg-surface-muted">Sign out</a>
              </div>
            </>
          )}
        </div>
      </div>
    </header>
  )
}
