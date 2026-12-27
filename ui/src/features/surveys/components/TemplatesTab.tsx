import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Plus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { Instrument } from '../api/types'
import { useInstruments } from '../hooks/queries'
import { useSurveysAccess } from '../hooks/useSurveysAccess'
import { versionStates } from '../model/enums'
import { failureOf, SURVEY_WORDS } from '../model/errors'
import { LoadFailure, LoadMore } from './parts'
import { SurveyFormModal } from './SurveyFormModal'

const columns: Column<Instrument>[] = [
  { header: 'Survey', accessor: (s) => <span className="font-semibold">{s.title}</span> },
  { header: 'Code', accessor: (s) => <span className="whitespace-nowrap">{s.code}</span> },
  {
    header: 'Newest version',
    accessor: ({ versions: [newest] }) =>
      newest && (
        <span className="flex flex-wrap items-center gap-2 whitespace-nowrap">
          Version {newest.template_version}
          <StatusPill {...versionStates[newest.status]} />
        </span>
      ),
  },
  { header: 'Questions', align: 'right', accessor: ({ versions: [newest] }) => <span className="tabular-nums">{newest?.question_count ?? 0}</span> },
  { header: 'Changed', accessor: (s) => <span className="whitespace-nowrap tabular-nums">{formatDate(s.updated_at)}</span> },
]

export function TemplatesTab() {
  const navigate = useNavigate()
  const { canManage } = useSurveysAccess()
  const { list, rows } = useInstruments()
  const [isAdding, setIsAdding] = useState(false)
  const open = ({ id }: Instrument) => void navigate(`/surveys/${encodeURIComponent(id)}`)
  return (
    <div className="space-y-4">
      {canManage && (
        <div className="flex justify-end">
          <Button variant="primary" onClick={() => setIsAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            New survey
          </Button>
        </div>
      )}
      {list.isError ? (
        <LoadFailure message={failureOf(list.error, 'Surveys could not be loaded. Try again shortly.', SURVEY_WORDS).message} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table columns={columns} rows={rows} rowKey={(s) => s.id} loading={list.isPending} emptyMessage="No surveys yet." onRowClick={open} />
          <LoadMore list={list} what="surveys" />
        </>
      )}
      {isAdding && <SurveyFormModal onClose={() => setIsAdding(false)} onSaved={open} />}
    </div>
  )
}
