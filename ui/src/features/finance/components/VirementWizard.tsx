import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Field, LoadFailure, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { MoneyField } from '@/components/ui/MoneyField'
import { Select } from '@/components/ui/Select'
import { formatMoney, type Currency } from '@/lib/money'
import type { CommitteeBudget, CommitteeBudgetSummary } from '../api/budgetTypes'
import { useCeilingMutations, useCommitteeBudget } from '../hooks/useCommitteeBudgets'
import { ceilingsAfter, movableOf, moveProblem, noNames, tierNeeds, tierOf, type CeilingChange, type Move } from '../model/budgetGovernance'
import { MAX_TEXT, reasonProblem, typedMinor } from '../model/validation'
import { QuietNote } from './parts'

const changeText = ({ before, after }: CeilingChange, currency: Currency) => `from ${formatMoney(before, currency)} to ${formatMoney(after, currency)}`

interface ConsequenceProps {
  move: Move
  sourceName: string
  targetName: string
  currency: Currency
}

/** Says what each ceiling becomes, by name and amount, and whose agreement it still needs. */
export function VirementConsequence({ move, sourceName, targetName, currency }: Readonly<ConsequenceProps>) {
  const { source, target } = ceilingsAfter(move)
  return (
    <div className="space-y-2 rounded-lg bg-surface-muted px-3 py-3 text-sm text-ink">
      <p>
        The ceiling of <strong>{sourceName}</strong> goes down {changeText(source, currency)}.
      </p>
      <p>
        The ceiling of <strong>{targetName}</strong> goes up {changeText(target, currency)}.
      </p>
      <p>{tierNeeds[tierOf(move)]} Nothing changes before then.</p>
    </div>
  )
}

interface Props {
  budget: CommitteeBudget
  /** Active budgets the money could go to: this one, others of the committee, and those shared with it. */
  targets: readonly CommitteeBudgetSummary[]
  isSafeguarding: boolean
  mutations: ReturnType<typeof useCeilingMutations>
  onClose: () => void
  onSaved: () => void
}

export function VirementWizard({ budget, targets, isSafeguarding, mutations, onClose, onSaved }: Readonly<Props>) {
  const { form, propose } = mutations
  const [sourceId, setSourceId] = useState('')
  const [targetBudgetId, setTargetBudgetId] = useState(budget.id)
  const [targetId, setTargetId] = useState('')
  const [amount, setAmount] = useState('')
  const [reason, setReason] = useState('')
  const [isReviewing, setIsReviewing] = useState(false)
  const loaded = useCommitteeBudget(targetBudgetId)
  const targetBudget = targetBudgetId === budget.id ? budget : loaded.data
  const source = budget.lines.find((line) => line.id === sourceId)
  const target = targetBudget?.lines.find((line) => line.id === targetId)
  const move: Move | null =
    source && target && targetBudget
      ? { source, target, amount: typedMinor(amount), isSameCommittee: targetBudget.workspace_id === budget.workspace_id, smallMax: budget.minor_virement_max_minor }
      : null

  const submit = () => {
    if (!move || !source || !target) return form.refuse('Choose the line the money comes from and the line it goes to.')
    const problem = moveProblem(move) ?? reasonProblem(reason)
    if (problem) return form.refuse(problem)
    if (!isReviewing) {
      form.clear()
      return setIsReviewing(true)
    }
    propose({ source_line_id: source.id, target_line_id: target.id, amount_minor: move.amount, reason: reason.trim() }, onSaved)
  }

  if (isReviewing && move && source && target) {
    return (
      <FormDrawer title={`Move ${formatMoney(move.amount, budget.currency)}?`} submitLabel="Propose this move" form={form} onSubmit={submit} onClose={onClose}>
        <VirementConsequence move={move} sourceName={source.description} targetName={target.description} currency={budget.currency} />
        <Button
          onClick={() => {
            form.clear()
            setIsReviewing(false)
          }}
        >
          Change something
        </Button>
      </FormDrawer>
    )
  }
  return (
    <FormDrawer
      title="Move money between lines"
      subtitle="You see what happens to both ceilings before you send this."
      submitLabel="See what changes"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="From">
        <Select value={sourceId} onChange={setSourceId}>
          <option value="">Choose a line</option>
          {budget.lines.map((line) => (
            <option key={line.id} value={line.id}>
              {line.description}, {formatMoney(movableOf(line), line.currency)} can move
            </option>
          ))}
        </Select>
      </Field>
      {targets.length > 1 && (
        <Field label="Budget it goes to">
          <Select
            value={targetBudgetId}
            onChange={(id) => {
              setTargetBudgetId(id)
              setTargetId('')
            }}
          >
            {targets.map((one) => (
              <option key={one.id} value={one.id}>
                {one.title}
                {one.workspace_id !== budget.workspace_id && `, ${one.committee_name}`}
              </option>
            ))}
          </Select>
        </Field>
      )}
      {!targetBudget && loaded.isError && <LoadFailure message="That budget could not be loaded." retry={loaded.refetch} busy={loaded.isFetching} />}
      <Field label="To">
        <Select value={targetId} onChange={setTargetId}>
          <option value="">{targetBudget || loaded.isError ? 'Choose a line' : 'Loading…'}</option>
          {targetBudget?.lines
            .filter((line) => line.id !== sourceId)
            .map((line) => (
              <option key={line.id} value={line.id}>
                {line.description}
              </option>
            ))}
        </Select>
      </Field>
      <MoneyField label="Amount" currency={budget.currency} currencies={[budget.currency]} onCurrency={() => undefined} amount={amount} onAmount={setAmount} disabled={form.busy} />
      {source && <QuietNote>{formatMoney(movableOf(source), budget.currency)} of this line is not reserved or paid.</QuietNote>}
      <TextField label="Reason" hint={noNames(isSafeguarding)} value={reason} maxLength={MAX_TEXT} onChange={setReason} />
    </FormDrawer>
  )
}
