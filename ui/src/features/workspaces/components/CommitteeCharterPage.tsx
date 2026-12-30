import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Loaded } from '@/components/records/Loaded'
import { Button } from '@/components/ui/Button'
import { formatDate } from '@/lib/dates'
import type { Workspace } from '../api/types'
import { useCommitteeMutations } from '../hooks/useWorkspaceMutations'
import { useWorkspace } from '../hooks/queries'
import { wordsOf } from '../model/words'
import { Fact, SectionHeading } from './parts'

function Charter({ committee, canArchive }: Readonly<{ committee: Workspace; canArchive: boolean }>) {
  const { form, archive } = useCommitteeMutations()
  const [isClosing, setIsClosing] = useState(false)
  const stop = () => {
    form.clear()
    setIsClosing(false)
  }
  return (
    <section className="space-y-4">
      <SectionHeading title="Charter">
        {canArchive && !committee.archived_at && (
          <Button size="sm" onClick={() => setIsClosing(true)}>
            Close committee
          </Button>
        )}
      </SectionHeading>
      {committee.archived_at && (
        <p className="rounded-xl border border-warning/40 bg-warning/10 px-4 py-3 text-sm text-ink">
          Closed on {formatDate(committee.archived_at)}. Its records can be read and not changed. Reason: {committee.archive_reason}
        </p>
      )}
      <p className="whitespace-pre-line wrap-break-word text-sm text-ink">{committee.charter_summary || 'Nobody has written a charter yet.'}</p>
      <dl className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Fact label="Code">{committee.code}</Fact>
        <Fact label="Kind">{wordsOf(committee.governance_kind)}</Fact>
        <Fact label="Votes needed to decide">{committee.quorum_count}</Fact>
        <Fact label="Motions about money">{committee.requires_dual_control_finance ? 'Closed by a second person' : 'Closed by one person'}</Fact>
        <Fact label="Records">{wordsOf(committee.default_sensitivity_tier)}</Fact>
        {committee.mandate_valid_until && <Fact label="Mandate ends">{formatDate(committee.mandate_valid_until)}</Fact>}
      </dl>
      <ConfirmActionDialog
        asking={
          isClosing
            ? {
                title: `Close ${committee.name}?`,
                consequence: 'Its records stay readable, but nobody can move, vote, plan or share anything in it again. Votes that are still open end as withdrawn. If a working group’s mandate has ended, money it still has reserved goes back to its fund pools. This cannot be undone.',
                confirm: 'Close committee',
                permanent: true,
                needsReason: true,
              }
            : null
        }
        form={form}
        onConfirm={(reason) => archive(committee, reason, stop)}
        onClose={stop}
      />
      {form.modal}
    </section>
  )
}

export function CommitteeCharterPage({ workspaceId, canArchive }: Readonly<{ workspaceId: string; canArchive: boolean }>) {
  return (
    <Loaded query={useWorkspace(workspaceId)} what="The charter">
      {(committee) => <Charter committee={committee} canArchive={canArchive} />}
    </Loaded>
  )
}
