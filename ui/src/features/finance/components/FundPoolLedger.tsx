import { useState } from 'react'
import { Plus } from 'lucide-react'
import { named, unknown } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { RecordsToggle } from '@/components/ui/RecordActions'
import { Table, type Column } from '@/components/ui/Table'
import { useSignedInUser } from '@/lib/session'
import { refusal } from '@/lib/permissions'
import { organizationContext } from '@/lib/authContext'
import type { FundPool } from '../api/types'
import { rowsOf } from '../hooks/paging'
import { usePoolAccess } from '../hooks/useFinanceAccess'
import { usePoolMutations, usePools } from '../hooks/usePools'
import { confirmArchivePool, confirmRestorePool } from '../model/viewModels'
import { ErrorNote, LoadFailure, LoadMore, Money, QuietNote } from './parts'
import { PoolDetail } from './PoolDetail'
import { DepositForm, PoolForm } from './PoolForms'
import { stepsColumn, type Step } from './stepsColumn'
import { useQuestion } from './useQuestion'

type Open = { form: 'pool'; id: string | null } | { form: 'deposit'; id: string } | null

/** The organization's fund pools: what each holds, who asked for money out of it, and every movement. */
export function FundPoolLedger() {
  const user = useSignedInUser()
  const { canView } = usePoolAccess()
  if (!canView) return <ErrorNote message={refusal(user, 'finance.pool.view', organizationContext())} />
  return <Pools />
}

function Pools() {
  const { canManage } = usePoolAccess()
  const [archived, setArchived] = useState(false)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [open, setOpen] = useState<Open>(null)
  const pools = usePools({ archived, enabled: true })
  const mutations = usePoolMutations()
  const question = useQuestion(mutations.form)
  const rows = rowsOf(pools.data)
  const byId = (id: string | null) => rows.find((p) => p.id === id) ?? null
  const selected = byId(selectedId)
  const depositing = open?.form === 'deposit' ? byId(open.id) : null

  const start = (next: Open) => () => {
    mutations.form.clear()
    question.say(null)
    setOpen(next)
  }
  const close = () => setOpen(null)
  const finish = (text: string) => () => {
    setOpen(null)
    question.say(text)
  }

  const stepsFor = (p: FundPool): (Step | false)[] => [
    { label: selectedId === p.id ? 'Hide' : 'Open', run: () => setSelectedId(selectedId === p.id ? null : p.id) },
    canManage && !archived && { label: 'Deposit', run: start({ form: 'deposit', id: p.id }) },
    canManage && !archived && { label: 'Edit', run: start({ form: 'pool', id: p.id }) },
    canManage && !archived && { label: 'Archive', run: question.ask(confirmArchivePool(p), (reason, saved) => mutations.archive(p, reason, saved), `${p.name} is archived.`) },
    canManage && archived && { label: 'Restore', run: question.ask(confirmRestorePool(p), (_, saved) => mutations.restore(p, saved), `${p.name} is restored.`) },
  ]

  const columns: Column<FundPool>[] = [
    { header: 'Fund pool', accessor: (p) => named(p.name, p.code) },
    { header: 'Holds', accessor: (p) => <Money minor={p.balance_minor} currency={p.currency} />, align: 'right' },
    ...(archived ? [{ header: 'Archive reason', accessor: (p: FundPool) => p.archive_reason || unknown() }] : []),
    ...stepsColumn(rows, stepsFor, mutations.form.busy),
  ]

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">Fund pools</h1>
          <QuietNote>Money the organization holds. Allocations are paid from here, and each step out of a pool takes a different person.</QuietNote>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <RecordsToggle
            archived={archived}
            onChange={(value) => {
              setArchived(value)
              setSelectedId(null)
            }}
          />
          {canManage && !archived && (
            <Button onClick={start({ form: 'pool', id: null })}>
              <Plus className="size-4" aria-hidden="true" />
              Fund pool
            </Button>
          )}
        </div>
      </div>
      {question.note}
      {pools.isError && !pools.data ? (
        <LoadFailure message={pools.error.message || 'The fund pools could not be loaded.'} retry={() => pools.refetch()} busy={pools.isFetching} />
      ) : (
        <Table columns={columns} rows={rows} rowKey={(p) => p.id} loading={pools.isPending} emptyMessage={archived ? 'No archived fund pools.' : 'No fund pools yet.'} />
      )}
      <LoadMore list={pools} what="pools" />
      {selected && <PoolDetail key={selected.id} pool={selected} />}

      {open?.form === 'pool' && (
        <PoolForm
          key={open.id ?? 'new'}
          mutations={mutations}
          isNew={open.id === null}
          latest={byId(open.id)}
          onClose={close}
          onSaved={finish('The fund pool is saved.')}
        />
      )}
      {depositing && <DepositForm pool={depositing} mutations={mutations} onClose={close} onSaved={finish(`The deposit into ${depositing.name} is recorded.`)} />}
      {/* The open form shows the identity check itself, so only one copy of it is on the page. */}
      {open === null && question.dialog}
    </div>
  )
}
