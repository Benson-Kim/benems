import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { stacked } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { RowAction } from '@/components/ui/RecordActions'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { formatDateTime } from '@/lib/dates'
import type { Mission, OperationsPack } from '../api/types'
import { usePacks } from '../hooks/queries'
import { usePackMutations } from '../hooks/usePackMutations'
import { loadFailure, TRIP_WORDS } from '../model/errors'
import { confirmWithdrawPack, packState } from '../model/viewModels'
import { OperationsPackModal } from './OperationsPackModal'
import { ErrorNote, LoadFailure, LoadMore, SavedNote, SectionHeading } from './parts'

const columns: Column<OperationsPack>[] = [
  { header: 'Prepared', accessor: (p) => stacked(formatDateTime(p.created_at), `Revision ${p.programme_revision}`) },
  { header: 'Purpose', accessor: (p) => <span className="wrap-break-word">{p.purpose}</span> },
  { header: 'Open until', accessor: (p) => formatDateTime(p.expires_at) },
  { header: 'Downloads', align: 'right', accessor: (p) => p.download_count },
  { header: 'State', accessor: (p) => <StatusPill {...packState(p)} /> },
]

export function PacksTab({ trip }: Readonly<{ trip: Mission }>) {
  const { list, rows } = usePacks(trip.id)
  const downloading = usePackMutations()
  const withdrawing = usePackMutations()
  const [isPreparing, setIsPreparing] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const [asking, setAsking] = useState<OperationsPack | null>(null)
  const actions: Column<OperationsPack> = {
    header: 'Actions',
    accessor: (p) =>
      p.is_open && (
        <div className="flex gap-1">
          <RowAction
            label="Download"
            disabled={downloading.form.busy}
            onClick={() => {
              setNote(null)
              downloading.download(p, trip.occurrence_code, () => setNote('The operations pack is downloaded. Keep the file private and delete it when you are done.'))
            }}
          />
          <RowAction
            label="Withdraw"
            onClick={() => {
              withdrawing.form.clear()
              setNote(null)
              setAsking(p)
            }}
          />
        </div>
      ),
  }

  return (
    <div className="space-y-6">
      <SectionHeading title="My operations packs">
        {!trip.archived_at && (
          <Button variant="primary" onClick={() => setIsPreparing(true)}>
            Prepare pack
          </Button>
        )}
      </SectionHeading>
      <p className="text-sm text-ink-soft">A pack stays open to you alone for 24 hours. Withdraw it earlier if it is no longer needed.</p>
      <SavedNote message={note} />
      <ErrorNote message={downloading.form.error} />
      {list.isError ? (
        <LoadFailure message={loadFailure(list.error, 'Your operations packs', TRIP_WORDS)} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table columns={[...columns, actions]} rows={rows} rowKey={(p) => p.id} loading={list.isPending} emptyMessage="You have not prepared a pack for this trip." />
          <LoadMore list={list} what="packs" />
        </>
      )}
      {isPreparing && (
        <OperationsPackModal
          trip={trip}
          onClose={() => setIsPreparing(false)}
          onPrepared={() => {
            setIsPreparing(false)
            setNote('The operations pack is ready to download.')
          }}
        />
      )}
      <ConfirmActionDialog
        asking={asking && confirmWithdrawPack(asking)}
        form={withdrawing.form}
        onConfirm={() =>
          asking &&
          withdrawing.withdraw(asking, () => {
            setAsking(null)
            setNote('The operations pack is withdrawn.')
          })
        }
        onClose={() => setAsking(null)}
      />
      {downloading.form.modal}
      {withdrawing.form.modal}
    </div>
  )
}
