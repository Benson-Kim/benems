import { useId, useState } from 'react'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { Select } from '@/components/ui/Select'
import { TextArea } from '@/components/ui/TextArea'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import {
  DEFAULT_INVITATION_HOURS,
  EMAIL_STATES,
  invitationProblem,
  invitationState,
  MAX_REASON,
  PAGE_SIZE,
  placeForRole,
  PRIVILEGED_ROLES,
  scopeLabel,
  SENSITIVITY_LABELS,
  SENSITIVITY_TIERS,
  type AccessAdminApi,
  type Invitation,
  type InvitationInput,
  type SensitivityTier,
} from '@/lib/accessAdmin'
import { formatDateTime } from '@/lib/dates'
import { reportUnlessStepUp, shown } from '@/lib/formErrors'
import { inputClass, labelClass } from '@/lib/formStyles'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { can } from '@/lib/permissions'
import { roleNames } from '@/lib/roleDefinitions'
import { useSignedInUser } from '@/lib/session'
import { useSubmitLock } from '@/lib/useSubmitLock'
import { Alert, OffsetPager, StatePill } from './AccessParts'
import { ScopePicker } from './ScopePicker'

type Api = Pick<AccessAdminApi, 'listInvitations' | 'createInvitation' | 'revokeInvitation' | 'listScopes'>

const LINK_LIFETIMES: readonly { hours: number; label: string }[] = [
  { hours: 24, label: '1 day' },
  { hours: DEFAULT_INVITATION_HOURS, label: '2 days' },
  { hours: 72, label: '3 days' },
  { hours: 168, label: '1 week' },
  { hours: 336, label: '2 weeks' },
]

const blankInvitation = (): InvitationInput => ({
  email: '',
  role: '',
  scope: { kind: 'EVENT', scopeId: null, includeDescendants: false },
  sensitivityTier: 'standard',
  expiresInHours: DEFAULT_INVITATION_HOURS,
  reason: '',
})

export function InvitationsPanel({ api }: Readonly<{ api: Api }>) {
  const user = useSignedInUser()
  const queryClient = useQueryClient()
  const ids = { email: useId(), role: useId(), tier: useId(), hours: useId(), reason: useId() }
  const [offset, setOffset] = useState(0)
  const invitations = useQuery({ queryKey: ['access-invitations', offset], queryFn: () => api.listInvitations(offset), placeholderData: keepPreviousData })
  const canInvite = can(user, 'access.invite')
  const canRevoke = can(user, 'access.revoke')
  const roles = roleNames.filter((r) => !PRIVILEGED_ROLES.includes(r) || can(user, 'access.grantPrivileged'))

  const [draft, setDraft] = useState<InvitationInput | null>(null)
  const [revoking, setRevoking] = useState<Invitation | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const keys = useKeyedIdempotency()
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('change who has access')

  // Read from the newest invitations only, so it can miss an older one and is a hint, not a rule
  const isInvitedAlready = invitations.data?.rows.some(
    (inv) => invitationState(inv) === 'open' && inv.intendedRole === draft?.role && inv.email.toLowerCase() === draft.email.trim().toLowerCase(),
  )

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['access-invitations'] })
  const patch = (next: Partial<InvitationInput>) => setDraft((d) => (d ? { ...d, ...next } : d))

  const send = () => {
    if (!draft) return
    const problem = invitationProblem(draft)
    if (problem) return setError(problem)
    const intent = `invite:${JSON.stringify(draft)}`
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        const created = await api.createInvitation(draft, keys.keyFor(intent))
        keys.done(intent)
        setDraft(null)
        setNotice(`${created.email} is invited. The link goes to that address only.`)
        refresh()
      }).catch(reportUnlessStepUp(setError, 'The invitation could not be made.')),
    )
  }

  const revoke = () => {
    if (!revoking) return
    const target = revoking
    const intent = `revoke:${target.id}`
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        try {
          await api.revokeInvitation(target.id, keys.keyFor(intent))
          keys.done(intent)
          setRevoking(null)
          setNotice(`The invitation to ${target.email} no longer works.`)
        } finally {
          refresh()
        }
      }).catch(reportUnlessStepUp(setError, 'The invitation could not be revoked.')),
    )
  }

  return (
    <div className="space-y-4" aria-busy={busy}>
      {stepUp.modal}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-ink-soft">An invitation emails a one-time sign-up link. The person gets the role when they accept it.</p>
        {canInvite && (
          <Button
            variant="primary"
            onClick={() => {
              setError(null)
              setNotice(null)
              setDraft(blankInvitation())
            }}
          >
            Invite someone
          </Button>
        )}
      </div>

      {notice && <Alert tone="success">{notice}</Alert>}
      {error && !draft && !revoking && <Alert>{error}</Alert>}
      {invitations.isPending && <p className="text-sm text-ink-soft">Loading invitations…</p>}
      {invitations.isError && <Alert>{shown(invitations.error, 'Invitations could not be loaded.')}</Alert>}
      {invitations.data?.rows.length === 0 && <p className="text-sm text-ink-soft">No invitations yet.</p>}
      {invitations.data && invitations.data.rows.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {invitations.data.rows.map((inv) => {
            const state = invitationState(inv)
            const email = state === 'open' && inv.emailState ? EMAIL_STATES[inv.emailState] : null
            return (
              <li key={inv.id} className="flex flex-wrap items-start justify-between gap-3 px-5 py-4 text-sm">
                <div className="min-w-0 space-y-1">
                  <p className="flex flex-wrap items-center gap-2 font-medium text-ink">
                    <span className="break-all">{inv.email}</span> <StatePill state={state} />
                  </p>
                  <p className="text-ink">
                    {inv.intendedRole} · {scopeLabel(inv)}
                  </p>
                  <p className="text-xs text-ink-soft">
                    {SENSITIVITY_LABELS[inv.sensitivityTier]}
                    {inv.expiresAt && state === 'open' ? ` · link works until ${formatDateTime(inv.expiresAt)}` : ''}
                  </p>
                  {email && <p className={`text-xs ${email.needsAction ? 'font-medium text-danger' : 'text-ink-soft'}`}>{email.text}</p>}
                </div>
                {canRevoke && state === 'open' && (
                  <Button
                    size="sm"
                    variant="danger"
                    disabled={busy}
                    onClick={() => {
                      setError(null)
                      setRevoking(inv)
                    }}
                  >
                    Revoke
                  </Button>
                )}
              </li>
            )
          })}
        </ul>
      )}
      {invitations.data && <OffsetPager offset={offset} pageSize={PAGE_SIZE} hasMore={invitations.data.hasMore} onChange={setOffset} disabled={invitations.isFetching} />}

      <Modal
        open={draft !== null}
        onClose={() => !busy && setDraft(null)}
        title="Invite someone"
        size="md"
        footer={
          <div className="flex justify-end gap-2">
            <Button disabled={busy} onClick={() => setDraft(null)}>
              Cancel
            </Button>
            <Button variant="primary" disabled={busy} onClick={send}>
              {busy ? 'Sending…' : 'Send invitation'}
            </Button>
          </div>
        }
      >
        {draft && (
          <div className="space-y-4">
            {error && <Alert>{error}</Alert>}
            <div className="space-y-1">
              <label htmlFor={ids.email} className={labelClass}>
                Email address
              </label>
              <input id={ids.email} type="email" autoComplete="off" className={inputClass} value={draft.email} disabled={busy} onChange={(e) => patch({ email: e.target.value })} />
            </div>
            <div className="space-y-1">
              <label htmlFor={ids.role} className={labelClass}>
                Role
              </label>
              <Select id={ids.role} value={draft.role} placeholder="Choose a role" disabled={busy} onChange={(role) => patch({ role, scope: placeForRole(role, draft.scope) })}>
                {roles.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </Select>
            </div>
            {isInvitedAlready && <p className="text-sm text-ink">{draft.email.trim()} already has an open invitation for this role. Sending another leaves both links working, unless you revoke the first.</p>}
            <ScopePicker api={api} role={draft.role} value={draft.scope} disabled={busy} onChange={(scope) => patch({ scope })} />
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1">
                <label htmlFor={ids.tier} className={labelClass}>
                  Records they may see
                </label>
                <Select id={ids.tier} value={draft.sensitivityTier} disabled={busy} onChange={(t) => patch({ sensitivityTier: t as SensitivityTier })}>
                  {SENSITIVITY_TIERS.map((t) => (
                    <option key={t} value={t}>
                      {SENSITIVITY_LABELS[t]}
                    </option>
                  ))}
                </Select>
              </div>
              <div className="space-y-1">
                <label htmlFor={ids.hours} className={labelClass}>
                  Link works for
                </label>
                <Select id={ids.hours} value={String(draft.expiresInHours)} disabled={busy} onChange={(h) => patch({ expiresInHours: Number(h) })}>
                  {LINK_LIFETIMES.map((l) => (
                    <option key={l.hours} value={String(l.hours)}>
                      {l.label}
                    </option>
                  ))}
                </Select>
              </div>
            </div>
            <div className="space-y-1">
              <label htmlFor={ids.reason} className={labelClass}>
                Reason
              </label>
              <TextArea id={ids.reason} rows={2} maxLength={MAX_REASON} value={draft.reason} disabled={busy} onChange={(e) => patch({ reason: e.target.value })} />
            </div>
          </div>
        )}
      </Modal>

      <Modal
        open={revoking !== null}
        onClose={() => !busy && setRevoking(null)}
        title="Revoke invitation"
        size="sm"
        footer={
          <div className="flex justify-end gap-2">
            <Button disabled={busy} onClick={() => setRevoking(null)}>
              Cancel
            </Button>
            <Button variant="danger" disabled={busy} onClick={revoke}>
              {busy ? 'Revoking…' : 'Revoke'}
            </Button>
          </div>
        }
      >
        {revoking && (
          <div className="space-y-3">
            {error && <Alert>{error}</Alert>}
            <p className="text-sm text-ink">The link for {revoking.email} stops working. Send a new invitation if they still need access.</p>
          </div>
        )}
      </Modal>
    </div>
  )
}
