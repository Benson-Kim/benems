import { Bell, Mail, Menu, Search, ChevronDown, LogOut, Settings, UserRound } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { Menu as DropdownMenu } from '@/components/ui/Menu'
import { signedInUser as user } from '@/lib/session'
import { IconButton } from '@/components/ui/Button'

interface HeaderProps {
  onMenuClick: () => void
}

export function Header({ onMenuClick }: HeaderProps) {
  const navigate = useNavigate()

  return (
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-3 border-b border-line bg-surface px-4 sm:px-6">
      <IconButton
        onClick={onMenuClick}
        aria-label="Open menu" size="lg" className="lg:hidden"
      >
        <Menu className="size-5" />
      </IconButton>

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
        <IconButton
          aria-label="Search" size="lg" className="sm:hidden"
        >
          <Search className="size-5" />
        </IconButton>

        <IconButton aria-label="Notifications" size="lg" className="relative">
          <Bell className="size-5" />
          <span className="absolute right-1 top-1 flex size-4 items-center justify-center rounded-full bg-brand-red text-[10px] font-semibold text-white">
            3
          </span>
        </IconButton>

        <IconButton aria-label="Messages" size="lg" className="relative">
          <Mail className="size-5" />
          <span className="absolute right-1 top-1 flex size-4 items-center justify-center rounded-full bg-action text-[10px] font-semibold text-white">
            2
          </span>
        </IconButton>

        <DropdownMenu
          align="right"
          trigger={
            <button
              type="button"
              aria-label={`Account: ${user.name}`}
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
          }
          items={[
            // Profile and sign-out have no pages to open
            { label: 'Profile', icon: UserRound, onClick: () => {} },
            { label: 'Settings', icon: Settings, onClick: () => navigate('/settings') },
            { label: 'Sign out', icon: LogOut, onClick: () => {}, variant: 'danger', divider: true },
          ]}
        />
      </div>
    </header>
  )
}
