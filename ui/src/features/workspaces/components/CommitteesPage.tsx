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
import type { Workspace } from '../api/types'
import { usePinnedRecords, useWorkspaces } from '../hooks/queries'
import { wordsOf } from '../model/words'
import { CompartmentSwitcher } from './CompartmentSwitcher'
import { CreateCommitteeDrawer } from './CreateCommitteeDrawer'
import { MotionCard } from './MotionCard'
import { SectionHeading } from './parts'
import { SchoolCoordinationCalendar } from './SchoolCoordinationCalendar'
import { VisitCard } from './VisitCard'

const columns: Column<Workspace>[] = [
  {
    header: 'Name',
    accessor: (row) => (
      <Link to={`/committees/${row.id}`} className="font-medium text-action hover:underline">
        {row.name}
      </Link>
    ),
    sortValue: (row) => row.name,
  },
  { header: 'Code', accessor: (row) => row.code, sortValue: (row) => row.code },
  { header: 'Kind', accessor: (row) => wordsOf(row.governance_kind), sortValue: (row) => row.governance_kind },
  { header: 'Status', accessor: (row) => <StatusPill label={row.archived_at ? 'Closed' : 'Working'} />, sortValue: (row) => row.archived_at },
]

function Register({ canCreate }: Readonly<{ canCreate: boolean }>) {
  const { list, rows } = useWorkspaces()
  const [isAdding, setIsAdding] = useState(false)
  return (
    <section className="space-y-4">
      <SectionHeading title="All committees">
        {canCreate && (
          <Button size="sm" variant="primary" onClick={() => setIsAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            Set up a committee
          </Button>
        )}
      </SectionHeading>
      {list.isFetchNextPageError && <ErrorNote message="More committees could not be loaded. Try again." />}
      <Loaded query={list} what="The committees">
        {() => (
          <>
            <Table columns={columns} rows={rows} rowKey={(row) => row.id} emptyMessage="No committee has been set up yet." />
            <LoadMore list={list} what="committees" />
          </>
        )}
      </Loaded>
      {isAdding && (
        <CreateCommitteeDrawer parents={rows.filter((row) => !row.archived_at && row.governance_kind !== 'working_group')} onClose={() => setIsAdding(false)} />
      )}
    </section>
  )
}

function PinnedRecords() {
  return (
    <section className="space-y-4">
      <SectionHeading title="Shared with you" />
      <Loaded query={usePinnedRecords()} what="The records shared with you">
        {(items) =>
          items.length === 0 ? (
            <p className="text-sm text-ink-soft">Nothing is shared with you right now.</p>
          ) : (
            <div className="space-y-4">
              {items.map(({ id, workspace_name, motion, window }) => (
                <div key={id} className="space-y-1.5">
                  <p className="text-xs text-ink-soft">{workspace_name}</p>
                  {motion && <MotionCard motion={motion} />}
                  {window && <VisitCard visit={window} />}
                </div>
              ))}
            </div>
          )
        }
      </Loaded>
    </section>
  )
}

export function CommitteesPage() {
  const user = useSignedInUser()
  const isGuest = can(user, 'workspace.viewPinned')
  const sitsOnOne = can(user, 'collaboration.view')
  const seesAll = can(user, 'workspace.view') && !sitsOnOne
  return (
    <div className="space-y-8">
      <PageHeading title="Committees">Each committee keeps its own records. Opening one closes the others in this tab.</PageHeading>
      {isGuest ? (
        <PinnedRecords />
      ) : (
        <section className="space-y-4">
          <SectionHeading title="Your committees" />
          <CompartmentSwitcher />
        </section>
      )}
      {seesAll && <Register canCreate={can(user, 'workspace.create')} />}
      {seesAll && can(user, 'coordination.view') && <SchoolCoordinationCalendar workspaceId={null} />}
    </div>
  )
}
