import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Card, Fact } from '@/components/records/layout'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { ErrorNote, LoadMore } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { can } from '@/lib/permissions'
import type { Confirmation } from '@/lib/records/types'
import { useSignedInUser } from '@/lib/session'
import { MERGE_STATUSES, type MergeParty, type MergeRequest, type MergeStatus } from './mergesApi'
import { useMergeDecision, useMerges } from './useMerges'

const statusWords: Record<MergeStatus, string> = { pending: 'Waiting', approved: 'Merged', rejected: 'Refused', lapsed: 'Out of date' }
const statusTone: Record<MergeStatus, string> = {
  pending: 'bg-warning/10 text-warning',
  approved: 'bg-success/10 text-success',
  rejected: 'bg-surface-muted text-ink-soft',
  lapsed: 'bg-surface-muted text-ink-soft',
}

type Decision = 'approve' | 'reject'

const nameOf = ({ full_name, kh_code }: MergeParty) => `${full_name} (${kh_code})`

function confirmationOf({ source, target }: MergeRequest, decision: Decision): Confirmation {
  if (decision === 'reject') {
    return { title: 'Refuse this merge?', consequence: `${nameOf(source)} and ${nameOf(target)} stay two records. The reason is kept with the request.`, confirm: 'Refuse', needsReason: true }
  }
  const account = source.has_account ? ' The account of the duplicate moves too.' : ''
  return {
    title: 'Merge these records?',
    consequence: `Family, notes, documents and cases of ${nameOf(source)} move to ${nameOf(target)}, and the duplicate is closed.${account} This cannot be undone here.`,
    confirm: 'Merge records',
    permanent: true,
  }
}

interface RowProps {
  row: MergeRequest
  mayDecide: boolean
  isOwn: boolean
  onDecide: (decision: Decision) => void
}

function Party({ label, party, isLinked }: Readonly<{ label: string; party: MergeParty; isLinked: boolean }>) {
  return <Fact label={label}>{isLinked ? <Link className="font-medium text-action hover:underline" to={`/beneficiaries/${party.id}`}>{nameOf(party)}</Link> : nameOf(party)}</Fact>
}

function MergeCard({ row, mayDecide, isOwn, onDecide }: Readonly<RowProps>) {
  const isWaiting = row.status === 'pending'
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-ink">{`${row.source.kh_code} into ${row.target.kh_code}`}</h2>
        <StatusPill label={statusWords[row.status]} tone={statusTone[row.status]} />
      </div>
      <dl className="grid gap-3 sm:grid-cols-2">
        <Party label="Duplicate, to be closed" party={row.source} isLinked={isWaiting} />
        <Party label="Record to keep" party={row.target} isLinked />
        <Fact label="Asked by">{`${row.requested_by_name || 'A colleague'}, ${formatDate(row.created_at)}`}</Fact>
        <Fact label="Why they are the same person">{row.reason}</Fact>
        {row.decided_at && <Fact label="Decided">{formatDate(row.decided_at)}</Fact>}
        {row.decision_note && <Fact label="Note">{row.decision_note}</Fact>}
      </dl>
      {isWaiting && row.is_stale && <p className="text-sm text-ink-soft">One of the records changed since, so this can no longer be approved. Refuse it, or ask for the merge again from the record to keep.</p>}
      {isWaiting && isOwn && <p className="text-sm text-ink-soft">You asked for this, so somebody else decides.</p>}
      {isWaiting && !isOwn && mayDecide && (
        <div className="flex justify-end gap-2">
          <Button size="sm" aria-label={`Refuse ${row.source.kh_code} into ${row.target.kh_code}`} onClick={() => onDecide('reject')}>
            Refuse
          </Button>
          {!row.is_stale && (
            <Button size="sm" variant="primary" aria-label={`Merge ${row.source.kh_code} into ${row.target.kh_code}`} onClick={() => onDecide('approve')}>
              Merge
            </Button>
          )}
        </div>
      )}
    </Card>
  )
}

/** Duplicates that somebody asked to have merged, until another person decides. */
export function MergeRequestsPage() {
  const user = useSignedInUser()
  const [status, setStatus] = useState<MergeStatus | 'all'>('pending')
  const [open, setOpen] = useState<{ row: MergeRequest; decision: Decision } | null>(null)
  const { list, rows } = useMerges(status === 'all' ? null : status)
  const { form, refresh, approve, reject } = useMergeDecision()
  const mayDecide = can(user, 'beneficiary.decideMerge')
  const close = () => {
    if (form.error) void refresh()
    form.clear()
    setOpen(null)
  }
  const confirm = (note: string) => {
    if (!open) return
    if (open.decision === 'approve') approve(open.row, close)
    else reject(open.row, note, close)
  }
  return (
    <div className="space-y-6">
      <PageHeading title="Merge requests">When one student has two records, one person asks for a merge and another decides. Ask from the record to keep: More, Merge Duplicate Record.</PageHeading>
      <FilterSelect label="Status" allLabel="Every status" value={status} options={MERGE_STATUSES} optionLabel={(one) => statusWords[one]} onChange={setStatus} className="block max-w-60" />
      {list.isFetchNextPageError && <ErrorNote message="More requests could not be loaded. Try again." />}
      <Loaded query={list} what="The merge requests">
        {() => (
          <div className="space-y-4">
            {rows.length === 0 && <p className="text-sm text-ink-soft">{status === 'pending' ? 'No merge is waiting for a decision.' : 'There are no such requests.'}</p>}
            {rows.map((row) => (
              <MergeCard
                key={row.id}
                row={row}
                mayDecide={mayDecide}
                isOwn={row.requested_by_id === user.accountId}
                onDecide={(decision) => {
                  form.clear()
                  setOpen({ row, decision })
                }}
              />
            ))}
            <LoadMore list={list} what="requests" />
          </div>
        )}
      </Loaded>
      <ConfirmActionDialog asking={open && confirmationOf(open.row, open.decision)} form={form} onConfirm={confirm} onClose={close} />
      {form.modal}
    </div>
  )
}
