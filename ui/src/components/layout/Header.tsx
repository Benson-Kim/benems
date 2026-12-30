import { useEffect, useState } from 'react'
import { ArrowLeftRight, Bell, Inbox, Mail, Menu, Search, ChevronDown, KeyRound, Laptop, LogOut, Send, Settings, ShieldCheck, UserRound } from 'lucide-react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { AccessSwitcher } from './AccessSwitcher'
import { GlobalSearchModal } from './GlobalSearchModal'
import { Button, IconButton } from '@/components/ui/Button'
import { Menu as DropdownMenu } from '@/components/ui/Menu'
import { Popover } from '@/components/ui/Popover'
import { SidePanel } from '@/components/ui/SidePanel'
import { formatDate } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import { fetchMessages, markMessageRead } from '@/lib/messages'
import { searchedWords } from '@/lib/globalSearch'
import { sectionFor } from '@/lib/nav'
import { toSafeInternalPath } from '@/lib/routeState'
import { can, canAccessPage, canAccessSection } from '@/lib/permissions'
import { useOwnGraduateId } from '@/lib/portal'
import { isServerApiMode } from '@/lib/apiMode'
import type { DutyScope } from '@/lib/missionTypes'
import { scopeLabel } from '@/lib/scopeKinds'
import { canSwitchAccess, sessionIdentityKey, useSignedInUser } from '@/lib/session'
import { authApi } from '@/lib/authApi'
import { markServerSignOutIncomplete } from '@/lib/authFlows'

interface HeaderProps {
  onMenuClick: () => void
}

const formatScope = (scope: DutyScope) => {
  if (scope.kind === 'ORGANIZATION') return 'Entire organization'
  if (scope.kind === 'EVENT') return `Event: ${scope.eventId}`
  return `School: ${scope.schoolName}`
}

export function Header({ onMenuClick }: HeaderProps) {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const user = useSignedInUser()
  const [searchOpen, setSearchOpen] = useState(false)
  const [notifOpen, setNotifOpen] = useState(false)
  const [profileOpen, setProfileOpen] = useState(false)
  const [accessOpen, setAccessOpen] = useState(false)
  const activeAccess = user.grants.find((choice) => choice.id === user.activeGrantId)
  const canSwitch = canSwitchAccess(user)

  const canSeeMessages = user.role === 'Graduate' || canAccessSection(user, 'Dashboard')
  const messagesHref = user.role === 'Graduate' ? '/my/messages' : '/messages'
  const ownGraduateId = useOwnGraduateId(user.memberId)
  const recipientId = user.role === 'Graduate' ? ownGraduateId : user.memberId
  const userKey = sessionIdentityKey(user)
  const { data: inbox, isLoading: inboxLoading, isError: inboxError, isFetching: inboxFetching, refetch: refetchInbox } = useQuery({
    queryKey: ['messages', userKey, recipientId, 'inbox', 1, null],
    queryFn: ({ signal }) => fetchMessages({ recipientId, view: 'inbox', page: 1, pageSize: 5 }, signal),
    enabled: user.authenticated && canSeeMessages && Boolean(recipientId),
  })
  const unreadCount = inbox?.unread ?? 0
  const unreadBadge = unreadCount > 99 ? '99+' : unreadCount
  const unreadItems = (inbox?.rows ?? []).filter((m) => !m.read).slice(0, 4)
  const canSeeSettings = canAccessSection(user, 'Settings')

  const [prevUserKey, setPrevUserKey] = useState(userKey)
  if (userKey !== prevUserKey) {
    setPrevUserKey(userKey)
    setNotifOpen(false)
    setSearchOpen(false)
    setProfileOpen(false)
    setAccessOpen(false)
  }

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.repeat) return
      if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        setSearchOpen((prev) => !prev)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [])

  const signOut = () => {
    setProfileOpen(false)
    setNotifOpen(false)
    setSearchOpen(false)
    // Signing out runs the session teardown: queries, cached records, object URLs and previews are dropped
    void authApi.signOut().catch(() => markServerSignOutIncomplete()).finally(() => {
      // Against the server a full page load also discards everything React still holds in memory
      if (!isServerApiMode) {
        void navigate('/login', { replace: true })
        return
      }
      const signIn = `${import.meta.env.BASE_URL.replace(/\/+$/, '')}/login`
      // The entry still names the page that was open, and the next person to sign in here would be sent to it
      window.history.replaceState(null, '', signIn)
      window.location.replace(signIn)
    })
  }

  return (
    <header className="sticky top-0 z-30 flex h-16 shrink-0 items-center gap-3 border-b border-line bg-surface px-4 sm:px-6">
      <IconButton onClick={onMenuClick} aria-label="Open menu" size="lg" className="lg:hidden">
        <Menu className="size-5" />
      </IconButton>

      <button
        type="button"
        onClick={() => setSearchOpen(true)}
        className="relative hidden max-w-md flex-1 items-center rounded-lg border border-line bg-surface-muted py-2 pl-9 pr-16 text-left text-sm text-ink-soft hover:border-action focus:border-action focus:bg-surface focus:outline-none sm:flex"
      >
        <Search className="pointer-events-none absolute left-3 size-4 text-ink-soft" />
        <span className="truncate">Search {searchedWords(user)}</span>
        <kbd className="absolute right-2.5 hidden rounded border border-line bg-surface px-1.5 py-0.5 text-[0.6875rem] font-medium text-ink-soft sm:inline-block">
          Ctrl + K
        </kbd>
      </button>

      <div className="ml-auto flex items-center gap-1 sm:gap-2">
        <IconButton aria-label="Search" size="lg" className="sm:hidden" onClick={() => setSearchOpen(true)}>
          <Search className="size-5" />
        </IconButton>

        {/* The server keeps no notifications yet, and an empty list would read as good news */}
        {canSeeMessages && !isServerApiMode && (
        <Popover
          open={notifOpen}
          onClose={() => setNotifOpen(false)}
          label="Notifications"
          align="right"
          className="w-80 p-3"
          trigger={
            <IconButton
              aria-label={unreadCount > 0 ? `Notifications (${unreadCount} unread)` : 'Notifications'}
              size="lg"
              className="relative"
              onClick={() => setNotifOpen((v) => !v)}
            >
              <Bell className="size-5" />
              {unreadCount > 0 && (
                <span aria-hidden="true" className="absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-brand-red px-1 text-[0.625rem] font-semibold tabular-nums text-white">
                  {unreadBadge}
                </span>
              )}
            </IconButton>
          }
        >
          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <p className="text-xs font-semibold uppercase tracking-wide text-ink-soft">Notifications</p>
              <button
                type="button"
                className="text-xs font-medium text-action hover:underline"
                onClick={() => {
                  setNotifOpen(false)
                  void navigate(messagesHref)
                }}
              >
                View all
              </button>
            </div>
            {inboxError ? (
              <div className="flex items-center justify-between gap-2">
                <p role="alert" className="text-xs text-danger">Could not load notifications.</p>
                <Button type="button" size="sm" disabled={inboxFetching} onClick={() => void refetchInbox()}>
                  {inboxFetching ? 'Trying…' : 'Try again'}
                </Button>
              </div>
            ) : inboxLoading ? (
              <p className="py-3 text-xs text-ink-soft">Loading notifications…</p>
            ) : unreadItems.length === 0 ? (
              <p className="py-3 text-xs text-ink-soft">You&rsquo;re all caught up.</p>
            ) : (
              <ul className="space-y-2">
                {unreadItems.map((m) => (
                  <li key={m.id}>
                    <button
                      type="button"
                      onClick={() => {
                        setNotifOpen(false)
                        if (!m.read && recipientId) {
                          void markMessageRead(recipientId, m.id, m.version, true)
                            .catch(() => undefined)
                            .finally(() => {
                              void queryClient.invalidateQueries({ queryKey: ['messages'] })
                            })
                        }
                        const safePath = toSafeInternalPath(m.path)
                        const sec = safePath ? sectionFor(safePath) : undefined
                        void navigate(!safePath || (sec && !canAccessPage(user, sec.label, safePath)) ? messagesHref : safePath)
                      }}
                      className="block w-full rounded-lg px-2.5 py-2 text-left hover:bg-surface-muted"
                    >
                      <span className="block text-[0.6875rem] font-semibold uppercase tracking-wide text-ink-soft">{m.topic}</span>
                      <span className="block truncate text-xs text-ink">{m.text}</span>
                      <span className="block text-[0.6875rem] text-ink-soft">{formatDate(m.sentAt)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Popover>

        )}

        {canSeeMessages && (
        <IconButton
          aria-label={unreadCount > 0 ? `Messages (${unreadCount} unread)` : 'Messages'}
          size="lg"
          className="relative"
          onClick={() => void navigate(messagesHref)}
        >
          <Mail className="size-5" />
          {unreadCount > 0 && (
            <span aria-hidden="true" className="absolute right-1 top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-action px-1 text-[0.625rem] font-semibold tabular-nums text-white">
              {unreadBadge}
            </span>
          )}
        </IconButton>
        )}

        <DropdownMenu
          align="right"
          trigger={
            <button
              type="button"
              aria-label={`Account: ${user.name} (${user.role}${canSwitch && activeAccess ? `, ${scopeLabel(activeAccess)}` : ''})`}
              className="flex items-center gap-2 rounded-lg py-1 pl-2 pr-1 hover:bg-surface-muted"
            >
              <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-brand-navy text-sm font-semibold text-white">
                {user.initials}
              </span>
              <span className="hidden text-left leading-tight sm:block">
                <span className="block max-w-40 truncate text-sm font-semibold text-ink md:max-w-56">{user.name}</span>
                <span className="block max-w-40 truncate text-xs text-ink-soft md:max-w-56">{user.role}</span>
                {canSwitch && activeAccess && <span className="block max-w-48 truncate text-[0.6875rem] text-ink-soft">{scopeLabel(activeAccess)}</span>}
              </span>
              <ChevronDown className="hidden size-4 shrink-0 text-ink-soft sm:block" />
            </button>
          }
          items={[
            { label: 'Profile', icon: UserRound, onClick: () => setProfileOpen(true) },
            ...(canSwitch ? [{ label: 'Switch access', icon: ArrowLeftRight, onClick: () => setAccessOpen(true) }] : []),
            ...(canSeeSettings
              ? [
                  { label: 'Security & MFA', icon: KeyRound, onClick: () => void navigate('/mfa/setup') },
                  { label: 'Active sessions', icon: Laptop, onClick: () => void navigate('/sessions') },
                  { label: 'My access requests', icon: Send, onClick: () => void navigate('/my-access-requests') },
                  { label: 'Settings', icon: Settings, onClick: () => void navigate('/settings') },
                ]
              : []),
            ...(can(user, 'access.roster') ? [{ label: 'Access & roles', icon: ShieldCheck, onClick: () => void navigate('/access') }] : []),
            ...(can(user, 'access.view') ? [{ label: 'Access requests', icon: Inbox, onClick: () => void navigate('/access-requests') }] : []),
            { label: 'Sign out', icon: LogOut, onClick: signOut, variant: 'danger', divider: true },
          ]}
        />
      </div>

      <AccessSwitcher open={accessOpen} onClose={() => setAccessOpen(false)} />

      <GlobalSearchModal open={searchOpen} onClose={() => setSearchOpen(false)} />

      <SidePanel
        open={profileOpen}
        onClose={() => setProfileOpen(false)}
        title={user.name}
        subtitle={user.role}
        footer={
          <div className="flex justify-end gap-2">
            <Button type="button" onClick={() => setProfileOpen(false)}>Close</Button>
          </div>
        }
      >
        <dl className="space-y-4 text-sm">
          {!isServerApiMode && (
            <div>
              <dt className={labelClass}>Member ID</dt>
              <dd className="font-medium text-ink">{user.memberId}</dd>
            </div>
          )}
          <div>
            <dt className={labelClass}>Active role</dt>
            <dd className="text-ink">{user.role}</dd>
          </div>
          <div>
            <dt className={labelClass}>Permitted scope</dt>
            <dd className="mt-1 space-y-1">
              {(activeAccess ? [scopeLabel(activeAccess)] : user.scope.map(formatScope)).map((label) => (
                <span key={label} className="block rounded bg-surface-muted px-2.5 py-1.5 text-xs text-ink">
                  {label}
                </span>
              ))}
            </dd>
          </div>
          {!isServerApiMode && (
            <p className="rounded-lg bg-surface-muted px-3 py-2 text-xs text-ink-soft">
              Role preview is for development and clears when you sign out.
            </p>
          )}
        </dl>
      </SidePanel>
    </header>
  )
}
