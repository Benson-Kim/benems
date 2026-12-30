import { useState } from 'react'
import { Archive, ArchiveRestore, EllipsisVertical, History, Pencil, Plus } from 'lucide-react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Button, IconButton } from '@/components/ui/Button'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { BankItem, QuestionKind } from '../api/types'
import { useBankItems } from '../hooks/queries'
import { useSurveysAccess } from '../hooks/useSurveysAccess'
import { useBankMutations } from '../hooks/useSurveysWrite'
import { confirmArchiveItem, confirmRestoreItem } from '../model/confirmations'
import { kindLabels } from '../model/enums'
import { BANK_WORDS, failureOf } from '../model/errors'
import { BankItemDrawer } from './BankItemDrawer'
import { BankVersionsDrawer } from './BankVersionsDrawer'
import { KindFilter } from './KindFilter'
import { LoadFailure, LoadMore, SavedNote } from './parts'

const columns: Column<BankItem>[] = [
  { header: 'Name', accessor: (item) => <span className="font-semibold">{item.name}</span> },
  { header: 'Question', accessor: (item) => <span className="wrap-break-word">{item.question.label}</span> },
  { header: 'Kind', accessor: (item) => <span className="whitespace-nowrap">{kindLabels[item.kind]}</span> },
  { header: 'Version', align: 'right', accessor: (item) => <span className="tabular-nums">{item.latest_number}</span> },
  { header: 'Changed', accessor: (item) => <span className="whitespace-nowrap tabular-nums">{formatDate(item.updated_at)}</span> },
]

type Open = { kind: 'new' } | { kind: 'edit' | 'versions' | 'step'; item: BankItem }

export function BankTab() {
  const { canManage, canChange } = useSurveysAccess()
  const [kind, setKind] = useState<QuestionKind | ''>('')
  const [archived, setArchived] = useState(false)
  const { list, rows } = useBankItems({ kind, archived })
  const { form, archive, restore } = useBankMutations()
  const [open, setOpen] = useState<Open | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const close = () => {
    setOpen(null)
    form.clear()
  }
  const done = (message: string) => {
    close()
    setNote(message)
  }
  const show = (next: Open) => {
    setNote(null)
    setOpen(next)
  }

  const menu = (item: BankItem): MenuItem[] => [
    { label: 'Earlier versions', icon: History, onClick: () => show({ kind: 'versions', item }) },
    ...(canChange(item) && !item.archived_at ? [{ label: 'Edit', icon: Pencil, onClick: () => show({ kind: 'edit', item }) }] : []),
    ...(canChange(item)
      ? [{ label: item.archived_at ? 'Restore' : 'Archive', icon: item.archived_at ? ArchiveRestore : Archive, onClick: () => show({ kind: 'step', item }) }]
      : []),
  ]
  const actions: Column<BankItem> = {
    header: 'Actions',
    accessor: (item) => (
      <Menu
        items={menu(item)}
        trigger={
          <IconButton aria-label={`Actions for ${item.name}`}>
            <EllipsisVertical className="size-4" />
          </IconButton>
        }
      />
    ),
  }
  const asked = open?.kind === 'step' ? open.item : null

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <RecordsToggle archived={archived} onChange={setArchived} />
        <KindFilter value={kind} onChange={setKind} />
        {canManage && (
          <Button variant="primary" className="ml-auto" onClick={() => show({ kind: 'new' })}>
            <Plus className="size-4" aria-hidden="true" />
            Add question
          </Button>
        )}
      </div>
      <SavedNote message={note} />
      {list.isError ? (
        <LoadFailure message={failureOf(list.error, 'The question bank could not be loaded. Try again shortly.', BANK_WORDS).message} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table
            columns={[...columns, actions]}
            rows={rows}
            rowKey={(item) => item.id}
            loading={list.isPending}
            emptyMessage={archived ? 'No archived questions.' : 'No questions yet. Add those you ask again and again.'}
            onRowClick={(item) => show({ kind: canChange(item) && !item.archived_at ? 'edit' : 'versions', item })}
            rowMenu={menu}
          />
          <LoadMore list={list} what="questions" />
        </>
      )}
      {open?.kind === 'new' && <BankItemDrawer item={null} onClose={close} onSaved={() => done('The question is in the bank.')} />}
      {open?.kind === 'edit' && <BankItemDrawer item={open.item} onClose={close} onSaved={() => done('The question is saved.')} />}
      {open?.kind === 'versions' && <BankVersionsDrawer item={open.item} onClose={close} />}
      <ConfirmActionDialog
        asking={asked && (asked.archived_at ? confirmRestoreItem(asked) : confirmArchiveItem(asked))}
        form={form}
        onConfirm={(reason) => {
          if (!asked) return
          if (asked.archived_at) restore(asked, () => done('The question is restored.'))
          else archive(asked, reason, () => done('The question is archived.'))
        }}
        onClose={close}
      />
      {form.modal}
    </div>
  )
}
