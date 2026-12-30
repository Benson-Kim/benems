import { useId, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Inbox } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { Segmented } from '@/components/ui/Segmented'
import { TextArea } from '@/components/ui/TextArea'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import {
  authApi,
  decisionNoteProblem,
  MAX_DECISION_NOTE,
  type AccessDecision,
  type AccessRequest,
  type AccessRequestStatus,
  type AuthApi,
} from '@/lib/authApi'
import { refusalLabel } from '@/lib/accessDenial'
import { isAccountId } from '@/lib/accessAdmin'
import { type PersonDetails } from '@/lib/accountPerson'
import { formatDateTime } from '@/lib/dates'
import { reportUnlessStepUp, shown } from '@/lib/formErrors'
import { labelClass } from '@/lib/formStyles'
import { useIntentIdempotencyKey } from '@/lib/idempotency'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useSubmitLock } from '@/lib/useSubmitLock'

const STATUSES: readonly AccessRequestStatus[] = ['submitted', 'resolved', 'declined']
const STATUS_LABELS: Record<AccessRequestStatus, string> = { submitted: 'Waiting', resolved: 'Resolved', declined: 'Declined' }
const EMPTY: Record<AccessRequestStatus, string> = {
  submitted: 'No access requests are waiting.',
  resolved: 'No resolved access requests.',
  declined: 'No declined access requests.',
}


type Api = Pick<AuthApi, 'listAccessRequests' | 'decideAccessRequest'>

interface Deciding {
  request: AccessRequest
  decision: AccessDecision
}

const of = (request: AccessRequest) => (request.requesterName ? `The request of ${request.requesterName} is` : 'The request is')

export function AccessRequestsPage({ api = authApi }: Readonly<{ api?: Api }>) {
  const user = useSignedInUser()
  const queryClient = useQueryClient()
  const [status, setStatus] = useState<AccessRequestStatus>('submitted')
  const queryKey = ['access-requests', user.memberId, status]
  const requests = useQuery({ queryKey, queryFn: () => api.listAccessRequests(status) })
  const canDecide = can(user, 'access.decide')
  const canGrant = can(user, 'access.grant')
  const [deciding, setDeciding] = useState<Deciding | null>(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const noteId = useId()
  const intent = useIntentIdempotencyKey()
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('decide an access request')

  const open = (request: AccessRequest, decision: AccessDecision) => {
    setError(null)
    setNote('')
    intent.renew()
    setDeciding({ request, decision })
  }

  const close = () => {
    if (!busy) setDeciding(null)
  }

  const confirm = () => {
    if (!deciding) return
    const problem = decisionNoteProblem(note)
    if (problem) {
      setError(problem)
      return
    }
    const { request, decision } = deciding
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        try {
          await api.decideAccessRequest(request.id, decision, note, intent.key)
          setDeciding(null)
          setNotice(decision === 'resolve' ? `${of(request)} resolved. Make the grant separately if it is needed.` : `${of(request)} declined.`)
        } finally {
          void queryClient.invalidateQueries({ queryKey: ['access-requests', user.memberId] })
        }
      }).catch(reportUnlessStepUp(setError, 'The access request could not be updated.')),
    )
  }

  return (
    <div className="mx-auto max-w-3xl space-y-6" aria-busy={busy}>
      <div className="space-y-1">
        <h1 className="flex items-center gap-2 text-2xl font-bold text-ink">
          <Inbox className="size-6 text-brand-navy" aria-hidden="true" />
          Access requests
        </h1>
        <p className="text-sm text-ink-soft">
          Requests people sent from a refused page. Resolving one records your decision; it does not grant access by itself.
        </p>
      </div>

      <Segmented
        aria-label="Request status"
        value={status}
        options={STATUSES}
        optionLabel={(s) => STATUS_LABELS[s]}
        onChange={(next) => {
          setNotice(null)
          setStatus(next)
        }}
      />

      {notice && (
        <p role="status" className="rounded-lg bg-success/10 px-3 py-2 text-sm text-success">
          {notice}
        </p>
      )}
      {requests.isPending && <p className="text-sm text-ink-soft">Loading requests…</p>}
      {requests.isError && (
        <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
          {shown(requests.error, 'Access requests could not be loaded.')}
        </p>
      )}
      {requests.data?.length === 0 && <p className="text-sm text-ink-soft">{EMPTY[status]}</p>}
      {requests.data && requests.data.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {requests.data.map((r) => {
            const own = r.requesterId !== '' && (r.requesterId === user.memberId || r.requesterId === user.accountId)
            return (
              <li key={r.id} className="space-y-2 px-5 py-4 text-sm">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 space-y-1">
                    <p className="text-ink">
                      <span className="font-medium">{r.requesterName || r.requesterEmail || 'Name not given'}</span>
                      {r.requesterName && r.requesterEmail && <span className="break-all text-ink-soft"> · {r.requesterEmail}</span>}
                    </p>
                    <p className="font-medium text-ink">
                      {r.kind === 'renewal' ? 'Renewal' : 'Access'} · <span className="break-all font-mono text-xs">{r.path}</span>
                    </p>
                    <p className="whitespace-pre-wrap break-words text-ink">{r.reason}</p>
                    <p className="text-xs text-ink-soft">
                      {r.refusal ? `Reported by the requester: ${refusalLabel(r.refusal)} · ` : ''}
                      {r.createdAt ? `Sent ${formatDateTime(r.createdAt)}` : ''}
                    </p>
                    {r.status !== 'submitted' && r.decisionNote && (
                      <p className="whitespace-pre-wrap break-words text-xs text-ink-soft">
                        Note{r.decidedAt ? ` (${formatDateTime(r.decidedAt)})` : ''}: {r.decisionNote}
                      </p>
                    )}
                  </div>
                  {r.status === 'submitted' && canDecide && !own && (
                    <div className="flex shrink-0 gap-2">
                      <Button size="sm" disabled={busy} onClick={() => open(r, 'decline')}>
                        Decline
                      </Button>
                      <Button size="sm" variant="primary" disabled={busy} onClick={() => open(r, 'resolve')}>
                        Resolve
                      </Button>
                    </div>
                  )}
                  {r.status === 'submitted' && own && <span className="text-xs text-ink-soft">Your own request: another administrator decides it</span>}
                  {canGrant && !own && r.status !== 'declined' && isAccountId(r.requesterId) && (
                    <Link className="shrink-0 text-xs font-medium text-brand-navy underline" to={`/access?tab=grants&grantTo=${encodeURIComponent(r.requesterId)}`} state={{ name: r.requesterName, email: r.requesterEmail } satisfies PersonDetails}>
                      Grant a role
                    </Link>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}

      <Modal
        open={deciding !== null}
        onClose={close}
        title={deciding?.decision === 'decline' ? 'Decline access request' : 'Resolve access request'}
        size="sm"
        footer={
          <div className="flex justify-end gap-2">
            <Button disabled={busy} onClick={close}>
              Cancel
            </Button>
            <Button variant={deciding?.decision === 'decline' ? 'danger' : 'primary'} disabled={busy || note.trim().length === 0} onClick={confirm}>
              {busy ? 'Saving…' : deciding?.decision === 'decline' ? 'Decline' : 'Resolve'}
            </Button>
          </div>
        }
      >
        <div className="space-y-2">
          {deciding?.decision === 'resolve' && (
            <p className="text-sm text-ink">Resolving does not grant access. If the person needs it, make the grant separately.</p>
          )}
          <label htmlFor={noteId} className={labelClass}>
            Note for the requester
          </label>
          <TextArea
            id={noteId}
            rows={3}
            maxLength={MAX_DECISION_NOTE}
            value={note}
            disabled={busy}
            onChange={(e) => {
              setNote(e.target.value)
              intent.renew()
            }}
          />
          {error && (
            <p role="alert" className="text-sm text-danger">
              {error}
            </p>
          )}
        </div>
      </Modal>
      {stepUp.modal}
    </div>
  )
}
