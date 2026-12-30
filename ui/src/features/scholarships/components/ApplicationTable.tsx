import { BeneficiaryIdentity } from '@/components/beneficiary/BeneficiaryIdentity'
import { named, stacked } from '@/components/programme/cells'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column, type SortState } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import { initialsOf } from '@/lib/teamMembers'
import type { ApplicationItem, ApplicationQuery } from '../api/types'
import { applicationStates } from '../model/enums'

type Sort = ApplicationQuery['sort']

const sortStateOf = (sort: Sort): SortState => (sort.startsWith('-') ? { key: sort.slice(1), dir: 'desc' } : { key: sort, dir: 'asc' })

function sortOf(state: SortState | null): Sort {
  if (state?.key === 'reference_code') return state.dir === 'asc' ? 'reference_code' : '-reference_code'
  return state?.key === 'created_at' && state.dir === 'asc' ? 'created_at' : '-created_at'
}

const columns: Column<ApplicationItem>[] = [
  {
    header: 'Graduate',
    accessor: (a) => <BeneficiaryIdentity initials={initialsOf(a.graduate_name)} name={a.graduate_name} detail={a.course_label} />,
  },
  { header: 'Reference', sortKey: 'reference_code', accessor: (a) => named(a.reference_code, a.cycle_label) },
  {
    header: 'Started',
    sortKey: 'created_at',
    accessor: (a) => named(formatDate(a.created_at), a.received_on ? `Received ${formatDate(a.received_on)}` : 'Not submitted'),
  },
  {
    header: 'State',
    accessor: (a) =>
      stacked(
        <StatusPill label={applicationStates[a.state].label} tone={applicationStates[a.state].tone} />,
        a.is_assigned_to_me && 'You are a reviewer',
      ),
  },
]

interface Props {
  emptyMessage: string
  rows: readonly ApplicationItem[]
  loading: boolean
  sort: Sort
  onSort: (sort: Sort) => void
  onOpen: (id: string) => void
}

export function ApplicationTable({ rows, loading, emptyMessage, sort, onSort, onOpen }: Readonly<Props>) {
  return (
    <Table
      columns={columns}
      rows={rows}
      rowKey={(a) => a.id}
      onRowClick={(a) => onOpen(a.id)}
      loading={loading}
      emptyMessage={emptyMessage}
      sort={sortStateOf(sort)}
      onSortChange={(next) => onSort(sortOf(next))}
    />
  )
}
