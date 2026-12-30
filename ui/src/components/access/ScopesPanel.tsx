import { useId, useState } from 'react'
import { keepPreviousData, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button } from '@/components/ui/Button'
import { Modal } from '@/components/ui/Modal'
import { Segmented } from '@/components/ui/Segmented'
import { Select } from '@/components/ui/Select'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import {
  isRetreatKind,
  listAllScopes,
  MAX_SCOPE_NAME,
  PAGE_SIZE,
  REGISTRABLE_KINDS,
  SCOPE_KIND_LABELS,
  isGraduateKind,
  scopeNameProblem,
  scopeQueryKey,
  type AccessAdminApi,
  type RegistrableKind,
} from '@/lib/accessAdmin'
import { reportUnlessStepUp, shown } from '@/lib/formErrors'
import { inputClass, labelClass } from '@/lib/formStyles'
import { useKeyedIdempotency } from '@/lib/idempotency'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useSubmitLock } from '@/lib/useSubmitLock'
import { Alert, OffsetPager } from './AccessParts'

type Api = Pick<AccessAdminApi, 'listScopes' | 'registerScope'>

interface Draft {
  kind: RegistrableKind
  name: string
  parentId: string | null
}

const PLURAL: Record<RegistrableKind, string> = { EVENT: 'Events', SCHOOL: 'Schools', RETREAT_DAY: 'Retreat days', RETREAT_SESSION: 'Retreat sessions', GRADUATE: 'Graduates', COMMITTEE: 'Committees', DONOR_PARTNER: 'Donor partners' }

export function ScopesPanel({ api }: Readonly<{ api: Api }>) {
  const user = useSignedInUser()
  const queryClient = useQueryClient()
  const ids = { kind: useId(), name: useId(), parent: useId() }
  const [kind, setKind] = useState<RegistrableKind>('EVENT')
  const [offset, setOffset] = useState(0)
  const scopes = useQuery({ queryKey: ['access-scopes', 'page', kind, offset], queryFn: () => api.listScopes({ kind, offset }), placeholderData: keepPreviousData })
  const canRegister = can(user, 'access.manageScopes')

  const [draft, setDraft] = useState<Draft | null>(null)
  const events = useQuery({ queryKey: scopeQueryKey('EVENT'), queryFn: () => listAllScopes(api, { kind: 'EVENT' }), enabled: draft !== null && isRetreatKind(draft.kind) })
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const keys = useKeyedIdempotency()
  const { run, busy } = useSubmitLock()
  const stepUp = useStepUpGate('register an event, school, retreat or graduate')

  const register = () => {
    if (!draft) return
    const parentId = isRetreatKind(draft.kind) ? draft.parentId : null
    const problem = scopeNameProblem(draft.kind, draft.name, parentId)
    if (problem) return setError(problem)
    const intent = `scope:${draft.kind}:${parentId ?? ''}:${draft.name.trim()}`
    stepUp.requireStepUp(() =>
      run(async () => {
        setError(null)
        const created = await api.registerScope(draft.kind, draft.name, parentId, keys.keyFor(intent))
        keys.done(intent)
        setDraft(null)
        setNotice(`${SCOPE_KIND_LABELS[created.kind]} “${created.name}” registered.`)
        void queryClient.invalidateQueries({ queryKey: ['access-scopes'] })
        // Registering an event or school links existing grants and invitations that named it by label
        void queryClient.invalidateQueries({ queryKey: ['access-grants'] })
        void queryClient.invalidateQueries({ queryKey: ['access-invitations'] })
      }).catch(reportUnlessStepUp(setError, 'The scope could not be registered.')),
    )
  }

  return (
    <div className="space-y-4" aria-busy={busy}>
      {stepUp.modal}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented
          aria-label="Kind of scope"
          value={kind}
          options={REGISTRABLE_KINDS}
          optionLabel={(k) => PLURAL[k]}
          onChange={(next) => {
            setNotice(null)
            setOffset(0)
            setKind(next)
          }}
        />
        {canRegister && (
          <Button
            variant="primary"
            onClick={() => {
              setError(null)
              setNotice(null)
              setDraft({ kind, name: '', parentId: null })
            }}
          >
            Register
          </Button>
        )}
      </div>

      {notice && <Alert tone="success">{notice}</Alert>}
      {scopes.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {scopes.isError && <Alert>{shown(scopes.error, 'The list could not be loaded.')}</Alert>}
      {scopes.data?.rows.length === 0 && <p className="text-sm text-ink-soft">No {PLURAL[kind].toLowerCase()} are registered yet.</p>}
      {scopes.data && scopes.data.rows.length > 0 && (
        <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
          {scopes.data.rows.map((s) => (
            <li key={s.id} className="px-5 py-3 text-sm">
              <p className="font-medium text-ink">{s.name}</p>
              {s.parentName && <p className="text-xs text-ink-soft">Part of {s.parentName}</p>}
            </li>
          ))}
        </ul>
      )}
      {scopes.data && <OffsetPager offset={offset} pageSize={PAGE_SIZE} hasMore={scopes.data.hasMore} onChange={setOffset} disabled={scopes.isFetching} />}

      <Modal
        open={draft !== null}
        onClose={() => !busy && setDraft(null)}
        title="Register a scope"
        size="sm"
        footer={
          <div className="flex justify-end gap-2">
            <Button disabled={busy} onClick={() => setDraft(null)}>
              Cancel
            </Button>
            <Button variant="primary" disabled={busy} onClick={register}>
              {busy ? 'Registering…' : 'Register'}
            </Button>
          </div>
        }
      >
        {draft && (
          <div className="space-y-4">
            {error && <Alert>{error}</Alert>}
            <div className="space-y-1">
              <label htmlFor={ids.kind} className={labelClass}>
                Kind
              </label>
              <Select id={ids.kind} value={draft.kind} disabled={busy} onChange={(k) => setDraft({ ...draft, kind: k as RegistrableKind, parentId: null })}>
                {REGISTRABLE_KINDS.map((k) => (
                  <option key={k} value={k}>
                    {SCOPE_KIND_LABELS[k]}
                  </option>
                ))}
              </Select>
            </div>
            {isRetreatKind(draft.kind) && (
              <div className="space-y-1">
                <label htmlFor={ids.parent} className={labelClass}>
                  Event it belongs to
                </label>
                <Select
                  id={ids.parent}
                  value={draft.parentId ?? ''}
                  placeholder={events.isPending ? 'Loading events…' : 'Choose an event'}
                  disabled={busy || events.isPending}
                  onChange={(p) => setDraft({ ...draft, parentId: p || null })}
                >
                  {(events.data?.scopes ?? []).map((e) => (
                    <option key={e.id} value={e.id}>
                      {e.name}
                    </option>
                  ))}
                </Select>
                {events.isError && <p className="text-xs text-danger">{shown(events.error, 'Events could not be loaded.')}</p>}
              </div>
            )}
            <div className="space-y-1">
              <label htmlFor={ids.name} className={labelClass}>
                {isGraduateKind(draft.kind) ? 'Beneficiary code' : 'Name'}
              </label>
              <input id={ids.name} className={inputClass} maxLength={MAX_SCOPE_NAME} value={draft.name} disabled={busy} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
              <p className="text-xs text-ink-soft">
                {isGraduateKind(draft.kind)
                  ? 'The code on their beneficiary record. Never enter their name here.'
                  : `Names are unique within their kind${isRetreatKind(draft.kind) ? ' and event' : ''}, whatever the capitals or spacing.`}
              </p>
              {draft.kind === 'SCHOOL' && (
                <p className="text-xs text-ink-soft">This only lets you give access. To keep students and visits for the school, it has to be added under Schools as well, with the same name. A leadership coordinator, records steward or system admin can do that.</p>
              )}
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}
