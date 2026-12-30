import { useId, useState } from 'react'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Modal } from '@/components/ui/Modal'
import { Select } from '@/components/ui/Select'
import { TextArea } from '@/components/ui/TextArea'
import { Checkbox } from '@/components/ui/Toggles'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import {
  grantProblem,
  grantState,
  MAX_REASON,
  PAGE_SIZE,
  placeForRole,
  PRIVILEGED_ROLES,
  reasonProblem,
  scopeLabel,
  SENSITIVITY_LABELS,
  SENSITIVITY_TIERS,
  type AccessAdminApi,
  type GrantInput,
  type RoleGrant,
  type SensitivityTier,
} from '@/lib/accessAdmin'
import { nameOf, type Person } from '@/lib/accountPerson'
import { formatDate, orgTodayIso } from '@/lib/dates'
import { reportUnlessStepUp, shown } from '@/lib/formErrors'
import { labelClass } from '@/lib/formStyles'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { actorHasOrgScope, can } from '@/lib/permissions'
import { roleNames } from '@/lib/roleDefinitions'
import { useSignedInUser } from '@/lib/session'
import { useSubmitLock } from '@/lib/useSubmitLock'
import { Alert, OffsetPager, StatePill } from './AccessParts'
import { AccountPicker } from './AccountPicker'
import { GranteeField } from './GranteeField'
import { ScopePicker } from './ScopePicker'

type Api = Pick<AccessAdminApi, 'listGrants' | 'createGrant' | 'revokeGrant' | 'listScopes' | 'findAccounts'>

const holderOf = (g: RoleGrant): Person => ({ id: g.userId, name: g.userName, email: g.userEmail ?? '' })

const blankGrant = (userId = ''): GrantInput => ({
  userId,
  role: '',
  scope: { kind: 'EVENT', scopeId: null, includeDescendants: false },
  sensitivityTier: 'standard',
  hasSafeguardingGrant: false,
  validUntilDate: '',
  reason: '',
})

export function GrantsPanel({ api, grantTo = null }: Readonly<{ api: Api; grantTo?: Person | null }>) {
  const user = useSignedInUser()
  const queryClient = useQueryClient()
  const ids = { role: useId(), tier: useId(), until: useId(), reason: useId(), revokeReason: useId() }
  const [filter, setFilter] = useState<Person | null>(grantTo)
  const [offset, setOffset] = useState(0)
  const grants = useQuery({
    queryKey: ['access-grants', filter?.id ?? '', offset],
    queryFn: () => api.listGrants({ userId: filter?.id, offset }),
    placeholderData: keepPreviousData,
  })
  const canGrant = can(user, 'access.grant')
  const canRevoke = can(user, 'access.revoke')
  const roles = roleNames.filter((r) => !PRIVILEGED_ROLES.includes(r) || can(user, 'access.grantPrivileged'))

  const [draft, setDraft] = useState<GrantInput | null>(grantTo && canGrant ? blankGrant(grantTo.id) : null)
  const [grantee, setGrantee] = useState<Person | null>(grantTo)
  const [isDateHeld, setIsDateHeld] = useState(false)
  const [revoking, setRevoking] = useState<RoleGrant | null>(null)
  const [revokeReason, setRevokeReason] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const keys = useKeyedIdempotency()
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('change who has access')

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ['access-grants'] })
  const patch = (next: Partial<GrantInput>) => setDraft((d) => (d ? { ...d, ...next } : d))

  const save = () => {
    if (!draft) return
    const problem = grantProblem(draft)
    if (problem) return setError(problem)
    const intent = `grant:${JSON.stringify(draft)}`
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        const created = await api.createGrant(draft, keys.keyFor(intent))
        keys.done(intent)
        setDraft(null)
        setNotice(`${created.role} granted to ${nameOf(holderOf(created))}: ${scopeLabel(created)}.`)
        refresh()
      }).catch(reportUnlessStepUp(setError, 'The role could not be granted.')),
    )
  }

  const revoke = () => {
    if (!revoking) return
    const problem = reasonProblem(revokeReason)
    if (problem) return setError(problem)
    const target = revoking
    const intent = `revoke:${target.id}:${revokeReason.trim()}`
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        try {
          await api.revokeGrant(target.id, revokeReason, keys.keyFor(intent))
          keys.done(intent)
          setRevoking(null)
          setNotice(`${target.role} revoked for ${nameOf(holderOf(target))}. Their sessions end at their next request.`)
        } finally {
          refresh()
        }
      }).catch(reportUnlessStepUp(setError, 'The grant could not be revoked.')),
    )
  }

  const openForm = () => {
    setError(null)
    setNotice(null)
    setGrantee(filter)
    setDraft(blankGrant(filter?.id))
  }

  const show = (person: Person | null) => {
    setError(null)
    setOffset(0)
    setFilter(person)
  }

  return (
    <div className="space-y-4" aria-busy={busy}>
      {stepUp.modal}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="w-full max-w-md">
          {canGrant && actorHasOrgScope(user) ? (
            <AccountPicker api={api} label="Show one person's grants" value={filter} onChange={show} />
          ) : filter ? (
            <p className="flex flex-wrap items-center gap-3 text-sm text-ink">
              Grants of {nameOf(filter)}
              <Button size="sm" onClick={() => show(null)}>
                Show everyone
              </Button>
            </p>
          ) : grants.data && (
            <p className="text-sm text-ink-soft">Choose a name in the list to see only that person&apos;s grants.</p>
          )}
          {filter && (
            <p className="mt-1 text-xs text-ink-soft">
              Account id: <span className="select-all break-all font-mono text-ink">{filter.id}</span>
            </p>
          )}
        </div>
        {canGrant && (
          <Button variant="primary" onClick={openForm}>
            Grant a role
          </Button>
        )}
      </div>

      {notice && <Alert tone="success">{notice}</Alert>}
      {error && !draft && !revoking && <Alert>{error}</Alert>}
      {grants.isPending && <p className="text-sm text-ink-soft">Loading grants…</p>}
      {grants.isError && <Alert>{shown(grants.error, 'Grants could not be loaded.')}</Alert>}
      {grants.data?.rows.length === 0 && <p className="text-sm text-ink-soft">{filter ? 'This person holds no grants.' : 'No grants yet.'}</p>}
      {grants.data && grants.data.rows.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {grants.data.rows.map((g) => {
            const state = grantState(g)
            return (
              <li key={g.id} className="flex flex-wrap items-start justify-between gap-3 px-5 py-4 text-sm">
                <div className="min-w-0 space-y-1">
                  <p className="min-w-0 text-ink">
                    {filter ? (
                      <span className="font-medium">{nameOf(holderOf(g))}</span>
                    ) : (
                      <button type="button" className="text-left font-medium text-brand-navy underline" onClick={() => show(holderOf(g))}>
                        {nameOf(holderOf(g))}
                      </button>
                    )}
                    {g.userName && g.userEmail && <span className="break-all text-ink-soft"> · {g.userEmail}</span>}
                  </p>
                  <p className="flex flex-wrap items-center gap-2 font-medium text-ink">
                    {g.role} <StatePill state={state} />
                  </p>
                  <p className="text-ink">{scopeLabel(g)}</p>
                  <p className="text-xs text-ink-soft">
                    {SENSITIVITY_LABELS[g.sensitivityTier]}
                    {g.hasSafeguardingGrant ? ' · safeguarding cleared' : ''}
                    {g.validUntil ? ` · until ${formatDate(g.validUntil.slice(0, 10))}` : ''}
                  </p>
                </div>
                {canRevoke && state !== 'revoked' && (
                  <Button
                    size="sm"
                    variant="danger"
                    disabled={busy}
                    onClick={() => {
                      setError(null)
                      setRevokeReason('')
                      setRevoking(g)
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
      {grants.data && <OffsetPager offset={offset} pageSize={PAGE_SIZE} hasMore={grants.data.hasMore} onChange={setOffset} disabled={grants.isFetching} />}

      <Modal
        open={draft !== null}
        onClose={() => !busy && setDraft(null)}
        title="Grant a role"
        size="md"
        footer={
          <div className="flex justify-end gap-2">
            <Button disabled={busy} onClick={() => setDraft(null)}>
              Cancel
            </Button>
            <Button variant="primary" disabled={busy || isDateHeld} onClick={save}>
              {busy ? 'Granting…' : 'Grant role'}
            </Button>
          </div>
        }
      >
        {draft && (
          <div className="space-y-4">
            {error && <Alert>{error}</Alert>}
            <GranteeField
              api={api}
              value={grantee}
              disabled={busy}
              onChange={(person) => {
                setGrantee(person)
                patch({ userId: person?.id ?? '' })
              }}
            />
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
                <label htmlFor={ids.until} className={labelClass}>
                  Last day (optional)
                </label>
                <DateField id={ids.until} value={draft.validUntilDate} min={orgTodayIso()} disabled={busy} onHeld={setIsDateHeld} onChange={(validUntilDate) => patch({ validUntilDate })} />
              </div>
            </div>
            <Checkbox
              label="Cleared for safeguarding records"
              checked={draft.hasSafeguardingGrant}
              disabled={busy}
              onChange={(e) => patch({ hasSafeguardingGrant: e.target.checked })}
            />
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
        title="Revoke grant"
        size="sm"
        footer={
          <div className="flex justify-end gap-2">
            <Button disabled={busy} onClick={() => setRevoking(null)}>
              Cancel
            </Button>
            <Button variant="danger" disabled={busy || revokeReason.trim().length === 0} onClick={revoke}>
              {busy ? 'Revoking…' : 'Revoke'}
            </Button>
          </div>
        }
      >
        {revoking && (
          <div className="space-y-3">
            {error && <Alert>{error}</Alert>}
            <p className="text-sm text-ink">
              {nameOf(holderOf(revoking))}: {revoking.role} · {scopeLabel(revoking)}. The person loses this access at their next request, and it cannot be undone; grant it again if needed.
            </p>
            <label htmlFor={ids.revokeReason} className={labelClass}>
              Reason
            </label>
            <TextArea id={ids.revokeReason} rows={2} maxLength={MAX_REASON} value={revokeReason} disabled={busy} onChange={(e) => setRevokeReason(e.target.value)} />
          </div>
        )}
      </Modal>
    </div>
  )
}
