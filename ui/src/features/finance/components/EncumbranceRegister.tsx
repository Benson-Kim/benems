import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { ErrorNote, Field, LoadMore, SavedNote, TextField } from '@/components/records/parts'
import { Loaded } from '@/components/records/Loaded'
import { Button } from '@/components/ui/Button'
import { MoneyField } from '@/components/ui/MoneyField'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import { formatMoney } from '@/lib/money'
import type { CommitteeBudget, Encumbrance, GovernanceLine, VarianceOverride } from '../api/budgetTypes'
import { useCeilingMutations, useEncumbranceMutations, useEncumbrances, useOverrides, useUsablePools } from '../hooks/useCommitteeBudgets'
import { ceilingOf, headroomOf, noNames, overrideBadges, overrideLeft, powersOf, sourceLabel, sourcesFor, type EncumbranceSource } from '../model/budgetGovernance'
import { amountUpTo, MAX_TEXT, reasonProblem, typedMinor } from '../model/validation'
import { typedAmount } from '../model/drafts'
import { MotionPicker } from './budgetParts'
import { Money, QuietNote } from './parts'

interface LineProps {
  budget: CommitteeBudget
  line: GovernanceLine
  isSafeguarding: boolean
}

interface FormProps extends LineProps {
  onClose: () => void
  onSaved: (note: string) => void
}

type EncumbranceMutations = ReturnType<typeof useEncumbranceMutations>
type CeilingMutations = ReturnType<typeof useCeilingMutations>

export function ReserveForm({ budget, line, isSafeguarding, mutations, onClose, onSaved }: Readonly<FormProps & { mutations: EncumbranceMutations }>) {
  const { form, encumber } = mutations
  const pools = useUsablePools(budget.id)
  const [poolId, setPoolId] = useState('')
  const [source, setSource] = useState<EncumbranceSource>(isSafeguarding ? 'SAFEGUARDING_CASE' : 'PURCHASE_COMMITMENT')
  const [description, setDescription] = useState('')
  const [amount, setAmount] = useState('')
  const left = headroomOf(line)

  const submit = () => {
    const minor = typedMinor(amount)
    if (!poolId) return form.refuse('Choose the fund pool this comes from.')
    if (!description.trim()) return form.refuse('Say what the money is reserved for.')
    const problem = amountUpTo(minor, left, `Only ${formatMoney(left, line.currency)} is left under this line.`)
    if (problem) return form.refuse(problem)
    encumber(line.id, { fund_pool_id: poolId, source_type: source, source_id: null, description: description.trim(), amount_minor: minor }, () =>
      onSaved(`${formatMoney(minor, line.currency)} is reserved.`),
    )
  }
  return (
    <FormDrawer
      title={`Reserve money for ${line.description}`}
      subtitle="Nobody else can use reserved money. It stays reserved until it is paid or given back."
      submitLabel="Reserve"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      <Field label="Fund pool">
        <Select value={poolId} onChange={setPoolId}>
          <option value="">{pools.isPending ? 'Loading…' : 'Choose a pool'}</option>
          {pools.data?.map((pool) => (
            <option key={pool.id} value={pool.id}>
              {pool.name} ({pool.code})
            </option>
          ))}
        </Select>
      </Field>
      {pools.isError && <ErrorNote message="The fund pools could not be loaded. Close this and try again." />}
      {pools.data?.length === 0 && <QuietNote>No fund pool in {budget.currency} is open to this committee.</QuietNote>}
      <Field label="Reserve it for">
        <Select value={source} onChange={(next) => setSource(next as EncumbranceSource)}>
          {sourcesFor(isSafeguarding).map((one) => (
            <option key={one} value={one}>
              {sourceLabel[one]}
            </option>
          ))}
        </Select>
      </Field>
      <TextField label="Description" hint={noNames(isSafeguarding)} value={description} maxLength={MAX_TEXT} onChange={setDescription} />
      <MoneyField label="Amount" currency={line.currency} currencies={[line.currency]} onCurrency={() => undefined} amount={amount} onAmount={setAmount} disabled={form.busy} />
      <QuietNote>{formatMoney(left, line.currency)} is left under this line.</QuietNote>
    </FormDrawer>
  )
}

interface AmountFormProps {
  title: string
  subtitle: string
  submitLabel: string
  start: string
  max: number
  tooMuch: string
  currency: GovernanceLine['currency']
  hint: string
  form: EncumbranceMutations['form']
  onSubmit: (minor: number, reason: string) => void
  onClose: () => void
}

function AmountAndReasonForm({ title, subtitle, submitLabel, start, max, tooMuch, currency, hint, form, onSubmit, onClose }: Readonly<AmountFormProps>) {
  const [amount, setAmount] = useState(start)
  const [reason, setReason] = useState('')
  const submit = () => {
    const problem = amountUpTo(typedMinor(amount), max, tooMuch) ?? reasonProblem(reason)
    if (problem) return form.refuse(problem)
    onSubmit(typedMinor(amount), reason.trim())
  }
  return (
    <FormDrawer title={title} subtitle={subtitle} submitLabel={submitLabel} form={form} onSubmit={submit} onClose={onClose}>
      <MoneyField label="Amount" currency={currency} currencies={[currency]} onCurrency={() => undefined} amount={amount} onAmount={setAmount} disabled={form.busy} />
      <TextField label="Reason" hint={hint} value={reason} maxLength={MAX_TEXT} onChange={setReason} />
    </FormDrawer>
  )
}

export function AllowOverrideForm({ budget, line, row, mutations, onClose, onSaved }: Readonly<Omit<FormProps, 'isSafeguarding'> & { row: VarianceOverride; mutations: CeilingMutations }>) {
  const { form, approveOverride } = mutations
  const [motionId, setMotionId] = useState('')
  const amount = formatMoney(row.amount_minor, line.currency)
  return (
    <FormDrawer
      title={`Let ${line.description} pass its ceiling?`}
      subtitle={`The ceiling rises by ${amount}, from ${formatMoney(ceilingOf(line), line.currency)} to ${formatMoney(ceilingOf(line) + row.amount_minor, line.currency)}. This cannot be taken back.`}
      submitLabel="Allow"
      form={form}
      onSubmit={() => approveOverride(row, motionId || null, () => onSaved(`The ceiling of ${line.description} rose by ${amount}.`))}
      onClose={onClose}
    >
      <p className="text-sm text-ink">
        {row.requested_by.name} asked for this: {row.reason}
      </p>
      <MotionPicker workspaceId={budget.workspace_id} value={motionId} none="No motion" onChange={setMotionId} />
    </FormDrawer>
  )
}

type Open = { form: 'reserve' } | { form: 'over' } | { form: 'release'; row: Encumbrance } | { form: 'allow'; row: VarianceOverride }

interface RegisterProps extends LineProps {
  /** False once the committee is closed. Its treasurer can still give money back, or the pool would never get it. */
  canWrite: boolean
}

/** Everything promised under one line, and leave given to pass its ceiling. */
export function EncumbranceRegister({ budget, line, isSafeguarding, canWrite }: Readonly<RegisterProps>) {
  const encumbrances = useEncumbrances(line.id)
  const overrides = useOverrides(line.id)
  // Held here, so opening a form again after a lost answer retries the same change
  const money = useEncumbranceMutations()
  const ceiling = useCeilingMutations()
  const [open, setOpen] = useState<Open | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const { keeps, approves } = powersOf(budget.own_office)
  const isActive = canWrite && budget.status === 'ACTIVE'
  const canAsk = keeps && isActive
  const askable = overrideLeft(line)
  const show = (next: Open) => () => {
    money.form.clear()
    ceiling.form.clear()
    setNote(null)
    setOpen(next)
  }
  const close = () => setOpen(null)
  const saved = (text: string) => {
    setNote(text)
    close()
  }

  const columns: Column<Encumbrance>[] = [
    { header: 'Reserved', accessor: (row) => formatDate(row.created_at) },
    { header: 'For', accessor: (row) => `${row.description}. ${sourceLabel[row.source_type]}` },
    { header: 'Fund pool', accessor: (row) => row.fund_pool_name },
    { header: 'By', accessor: (row) => row.created_by.name },
    { header: 'Amount', accessor: (row) => <Money minor={row.original_minor} currency={row.currency} />, align: 'right' },
    { header: 'Paid', accessor: (row) => <Money minor={row.disbursed_minor} currency={row.currency} />, align: 'right' },
    { header: 'Given back', accessor: (row) => <Money minor={row.released_minor} currency={row.currency} />, align: 'right' },
    { header: 'Still reserved', accessor: (row) => <Money minor={row.remaining_minor} currency={row.currency} />, align: 'right' },
    ...(keeps
      ? [
          {
            header: 'Step',
            accessor: (row: Encumbrance) =>
              row.remaining_minor > 0 && (
                <Button size="sm" onClick={show({ form: 'release', row })}>
                  Give back
                </Button>
              ),
          },
        ]
      : []),
  ]

  return (
    <section aria-label={`Reserved under ${line.description}`} className="space-y-4 border-t border-line pt-4">
      {canAsk && (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="primary" disabled={headroomOf(line) <= 0} onClick={show({ form: 'reserve' })}>
            Reserve money
          </Button>
          <Button size="sm" disabled={askable <= 0} onClick={show({ form: 'over' })}>
            Ask to pass the ceiling
          </Button>
        </div>
      )}
      <SavedNote message={note} />
      <Loaded query={encumbrances.list} what="What is reserved">
        {() => <Table columns={columns} rows={encumbrances.rows} rowKey={(row) => row.id} emptyMessage="Nothing is reserved under this line." />}
      </Loaded>
      <LoadMore list={encumbrances.list} what="reservations" />

      {overrides.rows.length > 0 && (
        <ul className="space-y-2">
          {overrides.rows.map((row) => (
            <li key={row.id} className="flex flex-wrap items-center justify-between gap-2 text-sm text-ink">
              <span className="wrap-break-word">
                {formatMoney(row.amount_minor, line.currency)} above the ceiling, asked for by {row.requested_by.name}: {row.reason}
                {row.approved_by && `. Allowed by ${row.approved_by.name}`}
              </span>
              <span className="flex items-center gap-2">
                <StatusPill {...overrideBadges[row.status]} />
                {approves && isActive && row.status === 'REQUESTED' && (
                  <Button size="sm" onClick={show({ form: 'allow', row })}>
                    Allow
                  </Button>
                )}
              </span>
            </li>
          ))}
        </ul>
      )}
      {overrides.list.isError && <ErrorNote message="Requests to pass the ceiling could not be loaded." />}
      <LoadMore list={overrides.list} what="requests" />

      {open?.form === 'reserve' && <ReserveForm budget={budget} line={line} isSafeguarding={isSafeguarding} mutations={money} onClose={close} onSaved={saved} />}
      {open?.form === 'release' && (
        <AmountAndReasonForm
          title="Give back reserved money"
          subtitle={`It returns to ${open.row.fund_pool_name} and to this line, where it can be used for something else.`}
          submitLabel="Give back"
          start={typedAmount(open.row.remaining_minor)}
          max={open.row.remaining_minor}
          tooMuch={`Only ${formatMoney(open.row.remaining_minor, line.currency)} is still reserved.`}
          currency={line.currency}
          hint={noNames(isSafeguarding)}
          form={money.form}
          onSubmit={(amount_minor, reason) => money.release(open.row, { amount_minor, reason }, () => saved(`${formatMoney(amount_minor, line.currency)} is free again.`))}
          onClose={close}
        />
      )}
      {open?.form === 'over' && (
        <AmountAndReasonForm
          title={`Ask to pass the ceiling of ${line.description}`}
          subtitle={`The chair or the approver decides. Everything allowed above a line’s ceiling stays within 15% of what was approved, so ${formatMoney(askable, line.currency)} can still be asked for.`}
          submitLabel="Send request"
          start=""
          max={askable}
          tooMuch={`At most ${formatMoney(askable, line.currency)} can still be asked for.`}
          currency={line.currency}
          hint={noNames(isSafeguarding)}
          form={ceiling.form}
          onSubmit={(amount_minor, reason) => ceiling.requestOverride(line.id, { amount_minor, reason }, () => saved('The request is sent. The chair or the approver decides.'))}
          onClose={close}
        />
      )}
      {open?.form === 'allow' && <AllowOverrideForm budget={budget} line={line} row={open.row} mutations={ceiling} onClose={close} onSaved={saved} />}
    </section>
  )
}
