import { useId } from 'react'
import { useLocation, useSearchParams } from 'react-router-dom'
import { ShieldCheck } from 'lucide-react'
import { Tabs } from '@/components/ui/Tabs'
import { GrantsPanel } from '@/components/access/GrantsPanel'
import { InvitationsPanel } from '@/components/access/InvitationsPanel'
import { ScopesPanel } from '@/components/access/ScopesPanel'
import { accessAdminApi, isAccountId, type AccessAdminApi } from '@/lib/accessAdmin'
import { personFrom } from '@/lib/accountPerson'

const TABS = [
  { value: 'grants', label: 'Grants' },
  { value: 'invitations', label: 'Invitations' },
  { value: 'scopes', label: 'Events, schools & retreats' },
]
type Tab = 'grants' | 'invitations' | 'scopes'
const isTab = (value: string | null): value is Tab => value === 'grants' || value === 'invitations' || value === 'scopes'

/** Who holds which role where. The server decides every change; this page only asks. */
export function AccessAdminPage({ api = accessAdminApi }: Readonly<{ api?: AccessAdminApi }>) {
  const tabsId = useId()
  const [params, setParams] = useSearchParams()
  const requested = params.get('tab')
  const tab: Tab = isTab(requested) ? requested : 'grants'
  const { state } = useLocation()
  const requestedFor = params.get('grantTo') ?? ''
  const grantTo = isAccountId(requestedFor) ? personFrom(requestedFor, state) : null

  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <ShieldCheck className="size-6 text-brand-navy" aria-hidden="true" />
          Access & roles
        </h1>
        <p className="text-sm text-ink-soft">Grant and revoke roles, invite people, and register the events, schools and retreats a role can apply to.</p>
      </div>
      <Tabs id={tabsId} aria-label="Access sections" items={TABS} value={tab} onChange={(next) => setParams({ tab: next }, { replace: true })} />
      {tab === 'grants' && <GrantsPanel key={requestedFor} api={api} grantTo={grantTo} />}
      {tab === 'invitations' && <InvitationsPanel api={api} />}
      {tab === 'scopes' && <ScopesPanel api={api} />}
    </div>
  )
}
