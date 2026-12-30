import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Archive, ArchiveRestore, MoreVertical, Pencil, Plus } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { SavedNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { IconButton } from '@/components/ui/Button'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { Pagination } from '@/components/ui/Pagination'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { SearchInput } from '@/components/ui/SearchInput'
import { Table, type Column } from '@/components/ui/Table'
import { useTableSort } from '@/components/ui/useTableSort'
import { SchoolDrawer } from '@/features/schools/SchoolDrawer'
import { loadSchools, schoolChoicesKey, type ServerSchool } from '@/features/schools/serverSchools'
import { useSchoolMutations } from '@/features/schools/useSchoolMutations'
import { errorText } from '@/lib/errors'
import { can } from '@/lib/permissions'
import type { Confirmation } from '@/lib/records/types'
import { useSignedInUser } from '@/lib/session'

const columns: Column<ServerSchool>[] = [
  { header: 'School', accessor: (s) => <span className="font-semibold text-ink">{s.name}</span>, sortValue: (s) => s.name },
  { header: 'Code', accessor: (s) => s.code, sortValue: (s) => s.code },
  { header: 'Category', accessor: (s) => s.category, sortValue: (s) => s.category },
  { header: 'Type', accessor: (s) => s.school_type, sortValue: (s) => s.school_type },
  { header: 'County', accessor: (s) => s.county, sortValue: (s) => s.county },
]

const none: ServerSchool[] = []

const confirmStep = ({ name, archived_at }: ServerSchool): Confirmation =>
  archived_at
    ? { title: `Restore ${name}?`, consequence: 'It is offered again for students, visits and access.', confirm: 'Restore' }
    : {
        title: `Archive ${name}?`,
        consequence: 'It is no longer offered for students and visits. Records that name it stay as they are. Its current students have to move first.',
        confirm: 'Archive',
        needsReason: true,
      }

const emptyMessage = (term: string, archived: boolean) => {
  if (term) return 'No schools match this search.'
  return archived ? 'No school is archived.' : 'No school has been added yet.'
}

type Open = { kind: 'new' } | { kind: 'edit' | 'step'; id: string }

/** The schools the server lets this person see. */
export function ServerSchools() {
  const mayManage = can(useSignedInUser(), 'school.manage')
  const [search, setSearch] = useState('')
  const [archived, setArchived] = useState(false)
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(10)
  const [open, setOpen] = useState<Open | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const { form, archive, restore } = useSchoolMutations()
  const { data = none, isPending, isError, error, isFetching, refetch } = useQuery({
    queryKey: archived ? [...schoolChoicesKey, 'archived'] : schoolChoicesKey,
    queryFn: ({ signal }) => loadSchools({ archived, signal }),
  })
  const term = search.trim().toLowerCase()
  const matches = data.filter((s) => !term || s.name.toLowerCase().includes(term) || s.code.toLowerCase().includes(term))

  const show = (next: Open) => {
    setNote(null)
    form.clear()
    setOpen(next)
  }
  const close = () => {
    form.clear()
    setOpen(null)
  }
  const done = (message: string) => {
    close()
    setNote(message)
  }
  const menu = (s: ServerSchool): MenuItem[] =>
    s.archived_at
      ? [{ label: 'Restore', icon: ArchiveRestore, onClick: () => show({ kind: 'step', id: s.id }) }]
      : [
          { label: 'Change', icon: Pencil, onClick: () => show({ kind: 'edit', id: s.id }) },
          { label: 'Archive', icon: Archive, onClick: () => show({ kind: 'step', id: s.id }) },
        ]
  const shownColumns: Column<ServerSchool>[] = mayManage
    ? [
        ...columns,
        {
          header: 'Actions',
          align: 'right',
          accessor: (s) => (
            <Menu
              items={menu(s)}
              trigger={
                <IconButton aria-label={`Actions for ${s.name}`}>
                  <MoreVertical className="size-4" />
                </IconButton>
              }
            />
          ),
        },
      ]
    : columns
  const sorting = useTableSort(matches, shownColumns, () => setPage(1))
  const start = (page - 1) * pageSize
  const chosen = open && open.kind !== 'new' ? (data.find((s) => s.id === open.id) ?? null) : null
  const asked = open?.kind === 'step' ? chosen : null

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h1 className="text-2xl font-bold text-ink">Schools</h1>
        {mayManage && (
          <Button variant="primary" onClick={() => show({ kind: 'new' })}>
            <Plus className="size-4" aria-hidden="true" />
            Add a school
          </Button>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <SearchInput
          label="Search schools"
          value={search}
          placeholder="Search by name or code"
          onChange={(value) => {
            setSearch(value)
            setPage(1)
          }}
        />
        {mayManage && (
          <RecordsToggle
            archived={archived}
            onChange={(next) => {
              setNote(null)
              setArchived(next)
              setPage(1)
            }}
          />
        )}
      </div>
      <SavedNote message={note} />
      {isError ? (
        <div role="alert" className="space-y-3">
          <p className="text-sm text-danger">{errorText(error, 'The schools could not be loaded.')}</p>
          <Button size="sm" disabled={isFetching} onClick={() => void refetch()}>
            {isFetching ? 'Retrying…' : 'Try again'}
          </Button>
        </div>
      ) : (
        <div className="space-y-4">
          <Table
            columns={shownColumns}
            rows={sorting.ordered.slice(start, start + pageSize)}
            {...sorting.tableProps}
            rowKey={(s) => s.id}
            loading={isPending}
            rowMenu={mayManage ? menu : undefined}
            emptyMessage={emptyMessage(term, archived)}
          />
          <Pagination
            page={page}
            pageSize={pageSize}
            totalItems={matches.length}
            itemLabel="schools"
            onPageChange={setPage}
            onPageSizeChange={(size) => {
              setPageSize(size)
              setPage(1)
            }}
          />
        </div>
      )}
      {open?.kind === 'new' && <SchoolDrawer school={null} onClose={close} onSaved={() => done('The school is added.')} />}
      {open?.kind === 'edit' && chosen && <SchoolDrawer key={chosen.id} school={chosen} onClose={close} onSaved={() => done('The school is saved.')} />}
      <ConfirmActionDialog
        asking={asked && confirmStep(asked)}
        form={form}
        onConfirm={(reason) => {
          if (!asked) return
          if (asked.archived_at) restore(asked, () => done(`${asked.name} is restored.`))
          else archive(asked, reason, () => done(`${asked.name} is archived.`))
        }}
        onClose={close}
      />
      {form.modal}
    </div>
  )
}
