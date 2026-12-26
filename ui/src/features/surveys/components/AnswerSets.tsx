import { useState } from 'react'
import { Table, type Column } from '@/components/ui/Table'
import { formatDateTime } from '@/lib/dates'
import type { AnswerSetSummary, Campaign } from '../api/types'
import { useAnswerSets } from '../hooks/queries'
import { CAMPAIGN_WORDS, failureOf } from '../model/errors'
import { AnswerSetDrawer } from './AnswerSetDrawer'
import { LoadFailure, LoadMore, Panel } from './parts'

const columns: Column<AnswerSetSummary>[] = [
  { header: 'Graduate', accessor: (row) => <span className="font-semibold">{row.full_name}</span> },
  { header: 'Code', accessor: (row) => <span className="whitespace-nowrap">{row.kh_code}</span> },
  { header: 'Sent', accessor: (row) => <span className="whitespace-nowrap tabular-nums">{formatDateTime(row.submitted_at)}</span> },
]

export function AnswerSets({ campaign }: Readonly<{ campaign: Campaign }>) {
  const { list, rows } = useAnswerSets(campaign.id, true)
  const [opened, setOpened] = useState<AnswerSetSummary | null>(null)
  return (
    <Panel title="Who has answered">
      {list.isError ? (
        <LoadFailure message={failureOf(list.error, 'The answers could not be loaded. Try again shortly.', CAMPAIGN_WORDS).message} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table columns={columns} rows={rows} rowKey={(row) => row.id} loading={list.isPending} emptyMessage="Nobody has answered yet." onRowClick={setOpened} />
          <LoadMore list={list} what="answers" />
        </>
      )}
      {opened && <AnswerSetDrawer summary={opened} onClose={() => setOpened(null)} />}
    </Panel>
  )
}
