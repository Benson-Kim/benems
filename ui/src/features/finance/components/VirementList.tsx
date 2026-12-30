import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { LoadMore } from '@/components/records/parts'
import { Loaded } from '@/components/records/Loaded'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { formatMoney } from '@/lib/money'
import type { CommitteeBudget, Virement } from '../api/budgetTypes'
import { useVirements, type useCeilingMutations } from '../hooks/useCommitteeBudgets'
import { isWaitingFor, powersOf, tierNeeds, virementBadges } from '../model/budgetGovernance'
import { MotionPicker } from './budgetParts'

type Mutations = ReturnType<typeof useCeilingMutations>

const lineIn = ({ description, committee_name }: Virement['source']) => `${description} (${committee_name})`

function AgreeForm({ row, workspaceId, mutations, onClose, onSaved }: Readonly<{ row: Virement; workspaceId: string; mutations: Mutations; onClose: () => void; onSaved: () => void }>) {
  const { form, approveVirement } = mutations
  const [motionId, setMotionId] = useState('')
  const isAccepting = row.status === 'SOURCE_APPROVED'
  const amount = formatMoney(row.amount_minor, row.currency)
  const goesOn = !isAccepting && row.tier === 'CROSS_COMMITTEE'
  return (
    <FormDrawer
      title={isAccepting ? `Accept ${amount}?` : `Agree to move ${amount}?`}
      subtitle={goesOn ? tierNeeds.CROSS_COMMITTEE : 'Both ceilings change at once. Moving it back takes a new move.'}
      submitLabel={isAccepting ? 'Accept' : 'Agree'}
      form={form}
      onSubmit={() => approveVirement(row, motionId || null, onSaved)}
      onClose={onClose}
    >
      <p className="text-sm text-ink">
        The ceiling of <strong>{lineIn(row.source)}</strong> goes down by {amount}, and the ceiling of <strong>{lineIn(row.target)}</strong> goes up by {amount}.
      </p>
      <p className="wrap-break-word text-sm text-ink">
        {row.proposed_by.name} gave this reason: {row.reason}
      </p>
      {!isAccepting && <MotionPicker workspaceId={workspaceId} value={motionId} none={row.tier === 'INTRA_MINOR' ? 'No motion, if it is still small enough' : undefined} onChange={setMotionId} />}
    </FormDrawer>
  )
}

export function VirementList({ budget, mutations, onSaved }: Readonly<{ budget: CommitteeBudget; mutations: Mutations; onSaved: (note: string) => void }>) {
  const { list, rows } = useVirements(budget.id)
  const [open, setOpen] = useState<Virement | null>(null)
  const { chairs } = powersOf(budget.own_office)
  return (
    <section aria-label="Moves between lines" className="space-y-3">
      <h3 className="text-sm font-semibold text-ink">Moves between lines</h3>
      <Loaded query={list} what="Moves between lines">
        {() =>
          rows.length === 0 ? (
            <p className="text-sm text-ink-soft">No money has been moved between lines.</p>
          ) : (
            <ul className="space-y-3">
              {rows.map((row) => (
                <li key={row.id} className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-line p-3">
                  <div className="min-w-0 space-y-1 text-sm text-ink">
                    <p className="wrap-break-word">
                      {formatMoney(row.amount_minor, row.currency)} from {lineIn(row.source)} to {lineIn(row.target)}
                    </p>
                    <p className="wrap-break-word text-xs text-ink-soft">
                      Proposed by {row.proposed_by.name}, {formatDate(row.proposed_at)}: {row.reason}
                      {row.approved_by && `. Agreed by ${row.approved_by.name}`}
                      {row.accepted_by && `. Accepted by ${row.accepted_by.name}`}
                    </p>
                  </div>
                  <span className="flex items-center gap-2">
                    <StatusPill {...virementBadges[row.status]} />
                    {chairs && isWaitingFor(row, budget.workspace_id) && (
                      <Button
                        size="sm"
                        variant="primary"
                        onClick={() => {
                          mutations.form.clear()
                          setOpen(row)
                        }}
                      >
                        {row.status === 'SOURCE_APPROVED' ? 'Accept' : 'Agree'}
                      </Button>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          )
        }
      </Loaded>
      <LoadMore list={list} what="moves" />
      {open && (
        <AgreeForm
          row={open}
          workspaceId={budget.workspace_id}
          mutations={mutations}
          onClose={() => setOpen(null)}
          onSaved={() => {
            setOpen(null)
            onSaved(open.status === 'PROPOSED' && open.tier === 'CROSS_COMMITTEE' ? 'Agreed. The other committee has to accept it now.' : 'The money is moved.')
          }}
        />
      )}
    </section>
  )
}
