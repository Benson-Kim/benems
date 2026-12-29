import { useState } from 'react'
import { Plus, X } from 'lucide-react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Field, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { MoneyField } from '@/components/ui/MoneyField'
import { Select } from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/Toggles'
import { currencies, type Currency } from '@/lib/money'
import type { BudgetTermsInput, CommitteeBudget, CommitteeBudgetSummary, PlannedLineInput } from '../api/budgetTypes'
import { useBudgetMutations, useBudgetSubjects } from '../hooks/useCommitteeBudgets'
import { HIERARCHY_LEVELS, levelLabel, MAX_BUDGET_LINES, MAX_BUDGET_TITLE, NAMES_A_SUBJECT, type HierarchyLevel } from '../model/budgetGovernance'
import { budgetLinesProblem, budgetTermsProblem, MAX_TEXT, typedMinor } from '../model/validation'
import { typedAmount } from '../model/drafts'
import { budgetCategories, wordsOf, type BudgetCategory } from '../model/enums'
import { MotionPicker } from './budgetParts'
import { QuietNote } from './parts'

type Mutations = ReturnType<typeof useBudgetMutations>

interface TermsProps {
  workspaceId: string
  /** Null for a new budget. */
  budget: CommitteeBudget | null
  /** Budgets this one could belong under. */
  others: readonly CommitteeBudgetSummary[]
  mutations: Mutations
  onClose: () => void
  onSaved: (saved: CommitteeBudget) => void
}

export function BudgetTermsForm({ workspaceId, budget, others, mutations, onClose, onSaved }: Readonly<TermsProps>) {
  const { form, create, update } = mutations
  const [level, setLevel] = useState<HierarchyLevel>(budget?.hierarchy_level ?? 'COMMITTEE')
  const [currency, setCurrency] = useState<Currency>(budget?.currency ?? 'KES')
  const [title, setTitle] = useState(budget?.title ?? '')
  const [startsOn, setStartsOn] = useState(budget?.starts_on ?? '')
  const [endsOn, setEndsOn] = useState(budget?.ends_on ?? '')
  const [smallMove, setSmallMove] = useState(typedAmount(budget?.minor_virement_max_minor ?? 0))
  const [parentId, setParentId] = useState(budget?.parent_id ?? '')
  const [subject, setSubject] = useState({ id: budget?.subject_id ?? '', name: budget?.subject_name ?? '' })
  const [search, setSearch] = useState('')
  const namesSubject = NAMES_A_SUBJECT.has(level)
  const subjects = useBudgetSubjects(workspaceId, level, search, namesSubject)
  const isAbove = (other: CommitteeBudgetSummary) => HIERARCHY_LEVELS.indexOf(other.hierarchy_level) < HIERARCHY_LEVELS.indexOf(level)
  // Event and school budgets sit side by side, so neither goes under the other
  const parents = others.filter((other) => other.id !== budget?.id && isAbove(other) && !(level === 'SCHOOL' && other.hierarchy_level === 'EVENT'))

  const submit = () => {
    const terms: BudgetTermsInput = {
      title: title.trim(),
      starts_on: startsOn,
      ends_on: endsOn,
      minor_virement_max_minor: typedMinor(smallMove || '0'),
      parent_id: parentId || null,
      subject_id: namesSubject ? subject.id || null : null,
    }
    const problem = budgetTermsProblem(terms, namesSubject)
    if (problem) return form.refuse(problem)
    if (budget) update(budget, terms, onSaved)
    else create({ ...terms, workspace_id: workspaceId, hierarchy_level: level, currency }, onSaved)
  }

  return (
    <FormDrawer
      title={budget ? 'Edit draft budget' : 'New budget'}
      subtitle={budget ? undefined : 'It starts as a draft. Nothing can be spent under it until the committee adopts it.'}
      submitLabel="Save"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="Title" value={title} maxLength={MAX_BUDGET_TITLE} onChange={setTitle} />
      {!budget && (
        <Field label="What it covers">
          <Select
            value={level}
            onChange={(next) => {
              setLevel(next as HierarchyLevel)
              setSubject({ id: '', name: '' })
              setParentId('')
            }}
          >
            {HIERARCHY_LEVELS.map((one) => (
              <option key={one} value={one}>
                {levelLabel[one]}
              </option>
            ))}
          </Select>
        </Field>
      )}
      {namesSubject && (
        <>
          <TextField label={`Find the ${levelLabel[level].toLowerCase()}`} value={search} maxLength={100} onChange={setSearch} />
          <Field label={levelLabel[level]}>
            <Select value={subject.id} onChange={(id) => setSubject({ id, name: subjects.data?.find((one) => one.id === id)?.name ?? subject.name })}>
              <option value="">{subjects.isPending ? 'Loading…' : 'Choose one'}</option>
              {subject.id && !subjects.data?.some((one) => one.id === subject.id) && <option value={subject.id}>{subject.name}</option>}
              {subjects.data?.map((one) => (
                <option key={one.id} value={one.id}>
                  {one.name}
                </option>
              ))}
            </Select>
          </Field>
        </>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="First day">
          <DateField value={startsOn} onChange={setStartsOn} />
        </Field>
        <Field label="Last day">
          <DateField value={endsOn} min={startsOn || undefined} onChange={setEndsOn} />
        </Field>
      </div>
      <MoneyField
        label="Largest move between lines without a motion"
        currency={currency}
        currencies={budget ? [currency] : currencies}
        onCurrency={setCurrency}
        amount={smallMove}
        onAmount={setSmallMove}
        disabled={form.busy}
      />
      <QuietNote>The chair can agree to moves up to this amount, as long as they stay within 10% of the line they come from.</QuietNote>
      <Field label="Belongs under, if anything">
        <Select value={parentId} onChange={setParentId}>
          <option value="">No other budget</option>
          {budget?.parent_id && !parents.some((one) => one.id === budget.parent_id) && <option value={budget.parent_id}>{budget.parent_title ?? 'A budget you cannot open'}</option>}
          {parents.map((one) => (
            <option key={one.id} value={one.id}>
              {one.title}
            </option>
          ))}
        </Select>
      </Field>
    </FormDrawer>
  )
}

interface DraftLine {
  key: number
  category: BudgetCategory
  description: string
  amount: string
  isOverhead: boolean
}

interface LinesProps {
  budget: CommitteeBudget
  mutations: Mutations
  onClose: () => void
  onSaved: (saved: CommitteeBudget) => void
}

export function BudgetLinesForm({ budget, mutations, onClose, onSaved }: Readonly<LinesProps>) {
  const { form, replaceLines } = mutations
  const blank = (key: number): DraftLine => ({ key, category: 'TRAVEL', description: '', amount: '', isOverhead: false })
  const [lines, setLines] = useState<DraftLine[]>(() =>
    budget.lines.length === 0
      ? [blank(0)]
      : budget.lines.map((line, key) => ({
          key,
          category: line.category,
          description: line.description,
          amount: typedAmount(line.approved_minor),
          isOverhead: line.is_admin_overhead,
        })),
  )
  const [nextKey, setNextKey] = useState(lines.length)
  const set = (key: number, change: Partial<DraftLine>) => setLines((rows) => rows.map((row) => (row.key === key ? { ...row, ...change } : row)))

  const submit = () => {
    const input: PlannedLineInput[] = lines.map((line) => ({
      category: line.category,
      description: line.description.trim(),
      amount_minor: typedMinor(line.amount),
      is_admin_overhead: line.isOverhead,
    }))
    const problem = budgetLinesProblem(input)
    if (problem) return form.refuse(problem)
    replaceLines(budget, input, onSaved)
  }

  return (
    <FormDrawer title={`Lines of ${budget.title}`} subtitle="Saving replaces every line of this draft with what is here." submitLabel="Save lines" form={form} onSubmit={submit} onClose={onClose}>
      {lines.map((line, index) => (
        <fieldset key={line.key} className="space-y-3 rounded-lg border border-line p-3">
          <legend className="px-1 text-xs font-medium text-ink-soft">Line {index + 1}</legend>
          <Field label="Category">
            <Select value={line.category} onChange={(category) => set(line.key, { category: category as BudgetCategory })}>
              {budgetCategories.map((one) => (
                <option key={one} value={one}>
                  {wordsOf(one)}
                </option>
              ))}
            </Select>
          </Field>
          <TextField label="Description" value={line.description} maxLength={MAX_TEXT} onChange={(description) => set(line.key, { description })} />
          <MoneyField
            label="Amount"
            currency={budget.currency}
            currencies={[budget.currency]}
            onCurrency={() => undefined}
            amount={line.amount}
            onAmount={(amount) => set(line.key, { amount })}
            disabled={form.busy}
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Checkbox label="Running cost, not programme work" checked={line.isOverhead} onChange={(e) => set(line.key, { isOverhead: e.target.checked })} />
            {lines.length > 1 && (
              <Button size="sm" onClick={() => setLines((rows) => rows.filter((row) => row.key !== line.key))} aria-label={`Remove line ${index + 1}`}>
                <X className="size-4" aria-hidden="true" />
                Remove
              </Button>
            )}
          </div>
        </fieldset>
      ))}
      <Button
        disabled={lines.length >= MAX_BUDGET_LINES}
        onClick={() => {
          setLines((rows) => [...rows, blank(nextKey)])
          setNextKey(nextKey + 1)
        }}
      >
        <Plus className="size-4" aria-hidden="true" />
        Add a line
      </Button>
    </FormDrawer>
  )
}

export function RatifyForm({ budget, mutations, onClose, onSaved }: Readonly<LinesProps>) {
  const { form, ratify } = mutations
  const [motionId, setMotionId] = useState('')
  const submit = () => {
    if (!motionId) return form.refuse('Choose the motion that adopted this budget.')
    ratify(budget, motionId, onSaved)
  }
  return (
    <FormDrawer
      title={`Ratify ${budget.title}`}
      subtitle="The budget takes effect at once. Its lines become ceilings, which then change only by a move or an override."
      submitLabel="Ratify"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <MotionPicker workspaceId={budget.workspace_id} value={motionId} onChange={setMotionId} />
    </FormDrawer>
  )
}
