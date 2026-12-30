import { useState } from 'react'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Inbox } from 'lucide-react'
import { Alert, OffsetPager, StatePill } from '@/components/access/AccessParts'
import { authApi, type AuthApi } from '@/lib/authApi'
import { formatDateTime } from '@/lib/dates'
import { shown } from '@/lib/formErrors'
import { useSignedInUser } from '@/lib/session'

// Pill colours: waiting reads as open, a decline in the refused colour
const STATE: Record<string, string> = { submitted: 'open', resolved: 'accepted', declined: 'revoked' }
const STATE_TEXT: Record<string, string> = { submitted: 'Waiting', resolved: 'Resolved', declined: 'Declined' }

/** The requests this person sent from refused pages, and what an administrator decided. */
export function MyAccessRequestsPage({ api = authApi }: Readonly<{ api?: Pick<AuthApi, 'listMyAccessRequests'> }>) {
  const user = useSignedInUser()
  const [offset, setOffset] = useState(0)
  const requests = useQuery({ queryKey: ['my-access-requests', user.memberId, offset], queryFn: () => api.listMyAccessRequests(offset), placeholderData: keepPreviousData })

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <Inbox className="size-6 text-brand-navy" aria-hidden="true" />
          My access requests
        </h1>
        <p className="text-sm text-ink-soft">Resolving a request records the decision; the role itself comes as a separate grant.</p>
      </div>
      {requests.isPending && <p className="text-sm text-ink-soft">Loading your requests…</p>}
      {requests.isError && <Alert>{shown(requests.error, 'Your access requests could not be loaded.')}</Alert>}
      {requests.data?.rows.length === 0 && <p className="text-sm text-ink-soft">You have not sent any access requests. When a page is closed to you, it asks why you need it and sends the request from there.</p>}
      {requests.data && requests.data.rows.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {requests.data.rows.map((r) => (
            <li key={r.id} className="space-y-1 px-5 py-4 text-sm">
              <p className="flex flex-wrap items-center gap-2 font-medium text-ink">
                {r.kind === 'renewal' ? 'Renewal' : 'Access'} · <span className="break-all font-mono text-xs">{r.path}</span>
                <StatePill state={STATE[r.status] ?? r.status} label={STATE_TEXT[r.status]} />
              </p>
              <p className="whitespace-pre-wrap break-words text-ink">{r.reason}</p>
              {r.createdAt && <p className="text-xs text-ink-soft">Sent {formatDateTime(r.createdAt)}</p>}
              {r.status !== 'submitted' && r.decisionNote && (
                <p className="whitespace-pre-wrap break-words text-xs text-ink-soft">
                  Note{r.decidedAt ? ` (${formatDateTime(r.decidedAt)})` : ''}: {r.decisionNote}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
      {requests.data && <OffsetPager offset={offset} pageSize={50} hasMore={requests.data.hasMore} onChange={setOffset} disabled={requests.isFetching} />}
    </div>
  )
}
