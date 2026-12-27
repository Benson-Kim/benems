import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Plus } from 'lucide-react'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { ErrorNote, LoadMore } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import type { Donor } from '../api/types'
import { useDonors } from '../hooks/queries'
import { partnerKindWords } from '../model/words'
import { DonorDrawer } from './DonorDrawer'

const columns: Column<Donor>[] = [
  {
    header: 'Name',
    accessor: (row) => (
      <Link to={`/donors/${row.id}`} className="font-medium text-action hover:underline">
        {row.display_name}
      </Link>
    ),
    sortValue: (row) => row.display_name,
  },
  { header: 'Reference', accessor: (row) => row.partner_code, sortValue: (row) => row.partner_code },
  { header: 'Kind', accessor: (row) => partnerKindWords[row.partner_kind], sortValue: (row) => row.partner_kind },
  { header: 'Status', accessor: (row) => <StatusPill label={row.archived_at ? 'Closed' : 'Active'} />, sortValue: (row) => row.archived_at },
]

export function DonorsPage() {
  const user = useSignedInUser()
  const { list, rows } = useDonors()
  const [isAdding, setIsAdding] = useState(false)
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageHeading title="Donors">What each donor supports, and what they may read. A donor never sees a record about a person.</PageHeading>
        {can(user, 'donor.manage') && (
          <Button variant="primary" onClick={() => setIsAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            Add a donor
          </Button>
        )}
      </div>
      {list.isFetchNextPageError && <ErrorNote message="More donors could not be loaded. Try again." />}
      <Loaded query={list} what="The donors">
        {() => (
          <>
            <Table columns={columns} rows={rows} rowKey={(row) => row.id} emptyMessage="No donor has been added yet." />
            <LoadMore list={list} what="donors" />
          </>
        )}
      </Loaded>
      {isAdding && <DonorDrawer onClose={() => setIsAdding(false)} />}
    </div>
  )
}
