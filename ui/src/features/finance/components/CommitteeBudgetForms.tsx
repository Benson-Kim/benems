import { useState } from 'react'
import { Plus, X } from 'lucide-react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Field, LoadFailure, TextField } from '@/components/records/parts'
import { useDraft } from '@/components/records/useDraft'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { MoneyField } from '@/components/ui/MoneyField'
import { Select } from '@/components/ui/Select'
import { Checkbox } from '@/components/ui/Toggles'
import { currencies, formatMoney, type Currency } from '@/lib/money'
import type { BudgetTermsInput, CommitteeBudget, CommitteeBudgetSummary, PlannedLineInput } from '../api/budgetTypes'
import { useBudgetMutations, useBudgetSubjects } from '../hooks/useCommitteeBudgets'
import { HIERARCHY_LEVELS, levelLabel, MAX_BUDGET_LINES, MAX_BUDGET_TITLE, NAMES_A_SUBJECT, noNames, type HierarchyLevel } from '../model/budgetGovernance'
import { budgetLinesProblem, budgetTermsProblem, MAX_TEXT, typedMinor } from '../model/validation'
import { typedAmount } from '../model/drafts'
import { budgetCategories, wordsOf, type BudgetCategory } from '../model/enums'
import { MotionPicker } from './budgetParts'
import { QuietNote } from './parts'

type Mutations = ReturnType<typeof useBudgetMutations>

interface FormProps {
  isSafeguarding: boolean
  mutations: Mutations
  onClose: () => void
  onSaved: (saved: CommitteeBudget) => void
}

const termsDraft = (budget: CommitteeBudget | null) => ({
  title: budget?.title ?? '',
  starts_on: budget?.starts_on ?? '',
  ends_on: budget?.ends_on ?? '',
  small_move: typedAmount(budget?.minor_virement_max_minor ?? 0),
  parent_id: budget?.parent_id ?? '',
  subject_id: budget?.subject_id ?? '',
})
const TERMS_WORDS = {
  labels: {
    title: 'Title',
    starts_on: 'First day',
    ends_on: 'Last day',
    small_move: 'Largest move between lines without a motion',
    parent_id: 'What it belongs under',
    subject_id: 'What it is for',
  },
  pairs: [['starts_on', 'ends_on']],
}

interface TermsProps extends FormProps {
  workspaceId: string
  /** Null for a new budget. */
  budget: CommitteeBudget | null
  /** Budgets this one could belong under. */
  others: readonly CommitteeBudgetSummary[]
}

export function BudgetTermsForm({ workspaceId, budget, others, isSafeguarding, mutations, onClose, onSaved }: Readonly<TermsProps>) {
  const { form, create, update } = mutations
  const [level, setLevel] = useState<HierarchyLevel>(budget?.hierarchy_level ?? 'COMMITTEE')
  const [currency, setCurrency] = useState<Currency>(budget?.currency ?? 'KES')
  const edit = useDraft(budget, termsDraft, TERMS_WORDS)
  const { draft, set } = edit
  const { title, starts_on: startsOn, ends_on: endsOn, small_move: smallMove, parent_id: parentId, subject_id: subjectId } = draft
  // The list only holds what the search found, so the name of the one chosen is kept beside it
  const [chosenName, setChosenName] = useState('')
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
      subject_id: namesSubject ? subjectId || null : null,
    }
    const problem = budgetTermsProblem(terms, namesSubject)
    if (problem) return form.refuse(problem)
    if (budget) update({ id: budget.id, version: edit.version }, terms, onSaved)
    else create({ ...terms, workspace_id: workspaceId, hierarchy_level: level, currency }, onSaved)
  }

  return (
    <FormDrawer
      title={budget ? 'Edit draft budget' : 'New budget'}
      subtitle={budget ? undefined : 'It starts as a draft. Nothing can be spent under it until the committee adopts it.'}
      submitLabel="Save"
      form={form}
      edit={budget ? edit : undefined}
      onSubmit={submit}
      onClose={onClose}
    >
      <TextField label="Title" hint={noNames(isSafeguarding)} value={title} maxLength={MAX_BUDGET_TITLE} onChange={(next) => set({ title: next })} />
      {!budget && (
        <Field label="What it covers">
          <Select
            value={level}
            onChange={(next) => {
              setLevel(next as HierarchyLevel)
              set({ subject_id: '', parent_id: '' })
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
            <Select
              value={subjectId}
              onChange={(id) => {
                set({ subject_id: id })
                setChosenName(subjects.data?.find((one) => one.id === id)?.name ?? '')
              }}
            >
              <option value="">{subjects.isPending ? 'Loading…' : 'Choose one'}</option>
              {subjectId && !subjects.data?.some((one) => one.id === subjectId) && (
                <option value={subjectId}>{subjectId === budget?.subject_id ? budget.subject_name : chosenName}</option>
              )}
              {subjects.data?.map((one) => (
                <option key={one.id} value={one.id}>
                  {one.name}
                </option>
              ))}
            </Select>
          </Field>
          {subjects.isError && <LoadFailure message="The names to choose from could not be loaded." retry={subjects.refetch} busy={subjects.isFetching} />}
        </>
      )}
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="First day">
          <DateField value={startsOn} onChange={(next) => set({ starts_on: next })} />
        </Field>
        <Field label="Last day">
          <DateField value={endsOn} min={startsOn || undefined} onChange={(next) => set({ ends_on: next })} />
        </Field>
      </div>
      <MoneyField
        label="Largest move between lines without a motion"
        currency={currency}
        currencies={budget ? [currency] : currencies}
        onCurrency={setCurrency}
        amount={smallMove}
        onAmount={(next) => set({ small_move: next })}
        disabled={form.busy}
      />
      <QuietNote>The chair can agree to moves up to this amount, as long as they stay within 10% of the line they come from.</QuietNote>
      <Field label="Belongs under, if anything">
        <Select value={parentId} onChange={(next) => set({ parent_id: next })}>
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

interface LinesProps extends FormProps {
  budget: CommitteeBudget
}

const blankLine = (key: number): DraftLine => ({ key, category: 'TRAVEL', description: '', amount: '', isOverhead: false })
const linesDraft = (budget: CommitteeBudget | null): { lines: DraftLine[] } => ({
  lines: (budget?.lines ?? []).map((line, key) => ({
    key,
    category: line.category,
    description: line.description,
    amount: typedAmount(line.approved_minor),
    isOverhead: line.is_admin_overhead,
  })),
})

export function BudgetLinesForm({ budget, isSafeguarding, mutations, onClose, onSaved }: Readonly<LinesProps>) {
  const { form, replaceLines } = mutations
  const edit = useDraft(budget, linesDraft, {
    labels: { lines: 'Lines' },
    inWords: () => `${budget.lines.length} lines, ${formatMoney(budget.totals.approved_minor, budget.currency)} in all`,
  })
  const lines = edit.draft.lines.length > 0 ? edit.draft.lines : [blankLine(0)]
  const set = (key: number, change: Partial<DraftLine>) => edit.set({ lines: lines.map((row) => (row.key === key ? { ...row, ...change } : row)) })

  const submit = () => {
    const input: PlannedLineInput[] = lines.map((line) => ({
      category: line.category,
      description: line.description.trim(),
      amount_minor: typedMinor(line.amount),
      is_admin_overhead: line.isOverhead,
    }))
    const problem = budgetLinesProblem(input)
    if (problem) return form.refuse(problem)
    replaceLines({ id: budget.id, version: edit.version }, input, onSaved)
  }

  return (
    <FormDrawer title={`Lines of ${budget.title}`} subtitle="Saving replaces every line of this draft with what is here." submitLabel="Save lines" form={form} edit={edit} onSubmit={submit} onClose={onClose}>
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
          <TextField label="Description" hint={noNames(isSafeguarding)} value={line.description} maxLength={MAX_TEXT} onChange={(description) => set(line.key, { description })} />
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
              <Button size="sm" onClick={() => edit.set({ lines: lines.filter((row) => row.key !== line.key) })} aria-label={`Remove line ${index + 1}`}>
                <X className="size-4" aria-hidden="true" />
                Remove
              </Button>
            )}
          </div>
        </fieldset>
      ))}
      <Button disabled={lines.length >= MAX_BUDGET_LINES} onClick={() => edit.set({ lines: [...lines, blankLine(Math.max(...lines.map((row) => row.key)) + 1)] })}>
        <Plus className="size-4" aria-hidden="true" />
        Add a line
      </Button>
    </FormDrawer>
  )
}

export function RatifyForm({ budget, mutations, onClose, onSaved }: Readonly<Omit<LinesProps, 'isSafeguarding'>>) {
  const { form, ratify } = mutations
  // The committee adopted the budget as it was read here, so a later version is never ratified in its place
  const [seen] = useState(budget)
  const isChanged = !form.busy && budget.version !== seen.version
  const [motionId, setMotionId] = useState('')
  const submit = () => {
    if (!motionId) return form.refuse('Choose the motion that adopted this budget.')
    ratify(seen, motionId, onSaved)
  }
  return (
    <FormDrawer
      title={`Ratify ${budget.title}`}
      subtitle="The budget takes effect at once. Its lines become ceilings, which then change only when money is moved or a line is allowed to pass its ceiling."
      submitLabel="Ratify"
      form={form}
      closed={isChanged ? 'This budget changed while you had it open. Close this and read it again before you ratify it.' : null}
      onSubmit={submit}
      onClose={onClose}
    >
      <MotionPicker workspaceId={budget.workspace_id} value={motionId} onChange={setMotionId} />
    </FormDrawer>
  )
}
