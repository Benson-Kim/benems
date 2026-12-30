import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Card, Fact, SectionHeading } from '@/components/records/layout'
import { Loaded } from '@/components/records/Loaded'
import { LoadMore, SavedNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { formatMoney } from '@/lib/money'
import type { Confirmation } from '@/lib/records/types'
import type { BudgetStep, CommitteeBudget, CommitteeBudgetSummary } from '../api/budgetTypes'
import { useBudgetMutations, useCeilingMutations, useCommitteeBudget, useCommitteeBudgets } from '../hooks/useCommitteeBudgets'
import { budgetBadges, ceilingOf, levelLabel, powersOf } from '../model/budgetGovernance'
import { wordsOf } from '../model/enums'
import { HeadroomBar } from './budgetParts'
import { BudgetLinesForm, BudgetTermsForm, RatifyForm } from './CommitteeBudgetForms'
import { EncumbranceRegister } from './EncumbranceRegister'
import { VirementList } from './VirementList'
import { VirementWizard } from './VirementWizard'

const steps: Record<BudgetStep, Confirmation> = {
  submit: {
    title: 'Send this budget to be ratified?',
    consequence: 'It cannot be changed while it waits. The chair or the approver ratifies it with the motion that adopted it, or it is turned back into a draft.',
    confirm: 'Send',
  },
  return: { title: 'Turn this back into a draft?', consequence: 'The treasurer can change it again, and has to send it again before it can be ratified.', confirm: 'Make it a draft' },
}

type OpenForm = 'terms' | 'lines' | 'ratify' | 'move'

interface OpenBudgetProps {
  /** Another committee than the page's keeps it. What is known here is the state of the page's own committee, so the
   * steps wait for the page of the one that keeps it. */
  isElsewhere: boolean
  budget: CommitteeBudget
  others: readonly CommitteeBudgetSummary[]
  isSafeguarding: boolean
  canWrite: boolean
}

export function OpenBudget({ budget: found, others, isElsewhere, isSafeguarding, canWrite }: Readonly<OpenBudgetProps>) {
  const budget = isElsewhere ? { ...found, own_office: null } : found
  const there = powersOf(isElsewhere ? found.own_office : null)
  const mutations = useBudgetMutations()
  const ceilings = useCeilingMutations()
  const [form, setForm] = useState<OpenForm | null>(null)
  const [step, setStep] = useState<BudgetStep | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [openLine, setOpenLine] = useState<string | null>(null)
  const { keeps, approves } = powersOf(canWrite ? budget.own_office : null)
  const isDraft = budget.status === 'DRAFT'
  const isWaiting = budget.status === 'PENDING_RATIFICATION'
  const show = (next: OpenForm) => () => {
    mutations.form.clear()
    ceilings.form.clear()
    setNote(null)
    setForm(next)
  }
  const ask = (next: BudgetStep) => () => {
    mutations.form.clear()
    setNote(null)
    setStep(next)
  }
  const close = () => setForm(null)
  const saved = (text: string) => () => {
    setNote(text)
    setForm(null)
    setStep(null)
  }
  const isInactive = isDraft || isWaiting
  const targets = [budget, ...others.filter((one) => one.id !== budget.id && one.status === 'ACTIVE' && one.currency === budget.currency)]

  return (
    <div className="space-y-4">
      <SectionHeading title={budget.title}>
        <div className="flex flex-wrap items-center gap-2">
          <StatusPill {...budgetBadges[budget.status]} />
          {keeps && isDraft && (
            <>
              <Button size="sm" onClick={show('terms')}>
                Edit
              </Button>
              <Button size="sm" onClick={show('lines')}>
                Edit lines
              </Button>
              <Button size="sm" variant="primary" disabled={budget.lines.length === 0} onClick={ask('submit')}>
                Send to be ratified
              </Button>
            </>
          )}
          {(keeps || approves) && isWaiting && (
            <Button size="sm" onClick={ask('return')}>
              Back to draft
            </Button>
          )}
          {approves && isWaiting && (
            <Button size="sm" variant="primary" onClick={show('ratify')}>
              Ratify
            </Button>
          )}
          {keeps && budget.status === 'ACTIVE' && (
            <Button size="sm" onClick={show('move')}>
              Move money
            </Button>
          )}
        </div>
      </SectionHeading>
      <SavedNote message={note} />
      {(there.keeps || there.approves) && <p className="text-sm text-ink-soft">To change this budget, open the page of the committee “{budget.committee_name}”.</p>}
      <dl className="grid gap-3 sm:grid-cols-3">
        <Fact label="Covers">
          {levelLabel[budget.hierarchy_level]}
          {budget.subject_name && `: ${budget.subject_name}`}
        </Fact>
        <Fact label="Runs">
          {formatDate(budget.starts_on)} to {formatDate(budget.ends_on)}
        </Fact>
        {budget.parent_id && <Fact label="Belongs under">{budget.parent_title ?? 'A budget you cannot open'}</Fact>}
        {budget.is_shared && <Fact label="Shared by">{budget.committee_name}</Fact>}
        {!budget.is_shared && isElsewhere && <Fact label="Committee">{budget.committee_name}</Fact>}
        {budget.ratified_by && (
          <Fact label="Ratified">
            By {budget.ratified_by.name}
            {budget.ratified_motion_title && `, with the motion “${budget.ratified_motion_title}”`}
          </Fact>
        )}
        {isWaiting && budget.submitted_by && <Fact label="Sent by">{budget.submitted_by.name}</Fact>}
      </dl>

      {budget.lines.length === 0 && <p className="text-sm text-ink-soft">This budget has no lines yet.</p>}
      <ul className="space-y-3">
        {budget.lines.map((line) => {
          const isOpen = openLine === line.id
          return (
            <li key={line.id} className="space-y-3 rounded-lg border border-line p-3">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <h3 className="wrap-break-word text-sm font-semibold text-ink">{line.description}</h3>
                  <p className="text-xs text-ink-soft">
                    {wordsOf(line.category)}
                    {line.is_admin_overhead && ', running cost'}. Ceiling {formatMoney(ceilingOf(line), line.currency)}
                    {line.variance_override_minor > 0 && `, of which ${formatMoney(line.variance_override_minor, line.currency)} was allowed above what was approved`}
                  </p>
                </div>
                {!isInactive && !budget.is_shared && (
                  <Button size="sm" aria-expanded={isOpen} onClick={() => setOpenLine(isOpen ? null : line.id)}>
                    {isOpen ? 'Hide reserved money' : 'Show reserved money'}
                  </Button>
                )}
              </div>
              <HeadroomBar figures={line} currency={line.currency} />
              {isOpen && <EncumbranceRegister budget={budget} line={line} isSafeguarding={isSafeguarding} canWrite={canWrite} />}
            </li>
          )
        })}
      </ul>
      {!isInactive && !budget.is_shared && <VirementList budget={canWrite ? budget : { ...budget, own_office: null }} mutations={ceilings} onSaved={setNote} />}

      {form === 'terms' && <BudgetTermsForm workspaceId={budget.workspace_id} budget={budget} others={others} isSafeguarding={isSafeguarding} mutations={mutations} onClose={close} onSaved={saved('The budget is saved.')} />}
      {form === 'lines' && <BudgetLinesForm budget={budget} isSafeguarding={isSafeguarding} mutations={mutations} onClose={close} onSaved={saved('The lines are saved.')} />}
      {form === 'ratify' && <RatifyForm budget={budget} mutations={mutations} onClose={close} onSaved={saved('The budget is in effect.')} />}
      {form === 'move' && <VirementWizard budget={budget} targets={targets} isSafeguarding={isSafeguarding} mutations={ceilings} onClose={close} onSaved={saved('The move is proposed. The chair has to agree to it.')} />}
      <ConfirmActionDialog
        asking={step && steps[step]}
        form={mutations.form}
        onConfirm={() => step && mutations.takeStep(budget, step, saved(step === 'submit' ? 'The budget is sent.' : 'The budget is a draft again.'))}
        onClose={() => setStep(null)}
      />
      {!form && mutations.form.modal}
    </div>
  )
}

interface Props {
  workspaceId: string
  office: string | null
  isSafeguarding: boolean
  /** False once the committee is closed, whose records can only be read. */
  canWrite: boolean
}

/** A committee's budgets, those other committees share with it, and the one that is open. */
export function CommitteeBudgetWorkbench({ workspaceId, office, isSafeguarding, canWrite }: Readonly<Props>) {
  const { list, rows } = useCommitteeBudgets(null)
  const mutations = useBudgetMutations()
  const [chosenId, setChosenId] = useState('')
  const [isAdding, setIsAdding] = useState(false)
  const open = useCommitteeBudget(chosenId)
  const { keeps } = powersOf(canWrite ? office : null)
  const hasOwn = rows.some((row) => row.workspace_id === workspaceId)
  return (
    <section className="space-y-4">
      <SectionHeading title="Budgets">
        {keeps && (
          <Button
            size="sm"
            variant="primary"
            onClick={() => {
              mutations.form.clear()
              setIsAdding(true)
            }}
          >
            New budget
          </Button>
        )}
      </SectionHeading>
      <Loaded query={list} what="The budgets">
        {() => (
          <>
            {!hasOwn && !list.hasNextPage && (
              <p className="text-sm text-ink-soft">{keeps ? 'This committee has no budget yet.' : 'This committee has no budget yet. Its treasurer prepares one.'}</p>
            )}
            <ul className="grid gap-3 lg:grid-cols-2">
              {rows.map((row) => (
                <li key={row.id}>
                  <Card>
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <h3 className="wrap-break-word text-sm font-semibold text-ink">{row.title}</h3>
                      <StatusPill {...budgetBadges[row.status]} />
                    </div>
                    <p className="text-xs text-ink-soft">
                      {levelLabel[row.hierarchy_level]}
                      {row.is_shared && `, shared by ${row.committee_name}`}
                      {!row.is_shared && row.workspace_id !== workspaceId && `, ${row.committee_name}`}. {formatDate(row.starts_on)} to {formatDate(row.ends_on)}
                    </p>
                    <HeadroomBar figures={row.totals} currency={row.currency} />
                    <Button size="sm" aria-pressed={row.id === chosenId} onClick={() => setChosenId(row.id === chosenId ? '' : row.id)}>
                      {row.id === chosenId ? 'Close' : 'Open'}
                    </Button>
                  </Card>
                </li>
              ))}
            </ul>
          </>
        )}
      </Loaded>
      <LoadMore list={list} what="budgets" />
      {chosenId && (
        <Loaded query={open} what="The budget">
          {(budget) => (
            <OpenBudget
              key={budget.id}
              budget={budget}
              others={rows}
              isElsewhere={budget.workspace_id !== workspaceId}
              isSafeguarding={isSafeguarding}
              canWrite={canWrite}
            />
          )}
        </Loaded>
      )}
      {isAdding && (
        <BudgetTermsForm
          workspaceId={workspaceId}
          budget={null}
          others={rows}
          isSafeguarding={isSafeguarding}
          mutations={mutations}
          onClose={() => setIsAdding(false)}
          onSaved={(budget) => {
            setIsAdding(false)
            setChosenId(budget.id)
          }}
        />
      )}
      {!isAdding && mutations.form.modal}
    </section>
  )
}
