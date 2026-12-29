import { useId, useState, type SubmitEvent } from 'react'
import { Plus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { TextArea } from '@/components/ui/TextArea'
import { formatDate, orgTodayIso } from '@/lib/dates'
import { inputClass } from '@/lib/formStyles'
import type { FiscalPeriod, FiscalYear } from '../api/ledgerTypes'
import { useFiscalYears, useLedgerAccess, usePeriodMutations, type PeriodMutations } from '../hooks/useLedger'
import { confirmAskToClose, confirmCloseForGood, confirmOpenAgain, confirmSoftClose, periodName, periodView, recordingWarning } from '../model/ledgerViews'
import { MAX_TEXT, reasonProblem } from '../model/validation'
import { ErrorNote, Field, FormPanel, LoadFailure, QuietNote } from './parts'
import { stepsColumn, type Step } from './stepsColumn'
import { useQuestion } from './useQuestion'

const HOURS = [4, 8, 24, 48, 72]
const USUAL_HOURS = 48
const MAX_YEAR_NAME = 32

type Open = { form: 'year' } | { form: 'reopen'; period: FiscalPeriod } | null

/** Fiscal years, and closing their periods. */
export function FiscalPeriods() {
  const { personId, canKeep, canApprove } = useLedgerAccess()
  const years = useFiscalYears()
  const mutations = usePeriodMutations()
  const question = useQuestion(mutations.form)
  const [open, setOpen] = useState<Open>(null)
  const today = orgTodayIso()
  const warning = recordingWarning(years.data?.items ?? [], today)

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

  const stepsFor = (p: FiscalPeriod): (Step | false)[] => {
    const view = periodView(p, personId)
    return [
      canKeep &&
        view.canSoftClose && {
          label: 'Close to daily entries',
          run: question.ask(confirmSoftClose(p, today), (_, saved) => mutations.move(p, 'soft-close', saved), `Period ${p.number} takes no more daily entries.`),
        },
      canKeep &&
        view.canAskToClose && {
          label: 'Ask to close for good',
          run: question.ask(confirmAskToClose(p), (_, saved) => mutations.move(p, 'request-hard-close', saved), 'The request is sent. Someone else has to approve it.'),
        },
      canApprove &&
        view.canCloseForGood && {
          label: 'Close for good',
          danger: true,
          run: question.ask(confirmCloseForGood(p), (_, saved) => mutations.move(p, 'approve-hard-close', saved), `Period ${p.number} is closed for good.`),
        },
      canKeep && view.canAskToReopen && { label: 'Ask to open again', run: start({ form: 'reopen', period: p }) },
      ...view.openable.slice(0, 1).map(
        (asked) =>
          canApprove && {
            label: 'Open again',
            danger: true,
            run: question.ask(confirmOpenAgain(p, asked), (_, saved) => mutations.openAgain(asked, saved), `Period ${p.number} is open for ${asked.hours} hours.`),
          },
      ),
    ]
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <QuietNote>Money can only be recorded while a period is open. Closing one for good, or opening it again, takes two people.</QuietNote>
        {canKeep && (
          <Button onClick={start({ form: 'year' })}>
            <Plus className="size-4" aria-hidden="true" />
            Fiscal year
          </Button>
        )}
      </div>
      {question.note}
      {years.isError && !years.data && (
        <LoadFailure message={years.error.message || 'The fiscal years could not be loaded.'} retry={() => years.refetch()} busy={years.isFetching} />
      )}
      {years.isPending && <QuietNote>Loading fiscal years…</QuietNote>}
      {years.data?.items.length === 0 && <QuietNote>No fiscal year is open yet, so no money can be recorded. Add one to begin.</QuietNote>}
      {warning && (
        <p role="status" className="text-sm text-warning">
          {warning}
        </p>
      )}
      {years.data?.items.map((year) => (
        <YearPeriods key={year.id} year={year} personId={personId} stepsFor={stepsFor} busy={mutations.form.busy} />
      ))}
      {open?.form === 'year' && <YearForm mutations={mutations} onClose={close} onSaved={finish('The fiscal year is open.')} />}
      {open?.form === 'reopen' && (
        <ReopenForm key={open.period.id} period={open.period} mutations={mutations} onClose={close} onSaved={finish('The request is sent. Someone else has to approve it.')} />
      )}
      {/* The open form shows the identity check itself, so only one copy of it is on the page. */}
      {open === null && question.dialog}
    </div>
  )
}

interface YearPeriodsProps {
  year: FiscalYear
  personId: string
  stepsFor: (period: FiscalPeriod) => (Step | false)[]
  busy: boolean
}

function YearPeriods({ year, personId, stepsFor, busy }: Readonly<YearPeriodsProps>) {
  const columns: Column<FiscalPeriod>[] = [
    { header: 'Period', accessor: periodName },
    {
      header: 'State',
      accessor: (p) => {
        const { badge, detail, ownPart } = periodView(p, personId)
        return (
          <span className="block space-y-1">
            <StatusPill label={badge.label} tone={badge.tone} />
            {detail && <span className="block text-xs text-ink-soft">{detail}</span>}
            {ownPart && <span className="block text-xs text-ink-soft">{ownPart}</span>}
          </span>
        )
      },
    },
    ...stepsColumn(year.periods, stepsFor, busy),
  ]
  return (
    <section aria-label={year.name} className="space-y-2">
      <h2 className="text-sm font-semibold text-ink">
        {year.name}, {formatDate(year.starts_on)} to {formatDate(year.ends_on)}
      </h2>
      <Table columns={columns} rows={year.periods} rowKey={(p) => p.id} />
    </section>
  )
}

interface FormProps {
  mutations: PeriodMutations
  onClose: () => void
  onSaved: () => void
}

function YearForm({ mutations, onClose, onSaved }: Readonly<FormProps>) {
  const formId = useId()
  const { form, createYear } = mutations
  const [name, setName] = useState('')
  const [startsOn, setStartsOn] = useState('')

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    if (!name.trim()) return form.refuse('Give the year a name, such as 2027.')
    if (!startsOn.endsWith('-01')) return form.refuse('A fiscal year starts on the first day of a month.')
    createYear({ name: name.trim(), starts_on: startsOn }, onSaved)
  }

  return (
    <FormPanel
      id={formId}
      title="New fiscal year"
      subtitle="Twelve months from the day it starts, and a thirteenth period for adjustments. Its dates never change."
      submitLabel="Open year"
      form={form}
      blocked={false}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <fieldset disabled={form.busy} className="space-y-4">
          <Field label="Name">
            <input className={inputClass} value={name} maxLength={MAX_YEAR_NAME} onChange={(e) => setName(e.target.value)} autoFocus />
          </Field>
          <Field label="First day">
            <DateField value={startsOn} onChange={setStartsOn} disabled={form.busy} label="First day" />
          </Field>
        </fieldset>
      </form>
    </FormPanel>
  )
}

function ReopenForm({ period, mutations, onClose, onSaved }: Readonly<FormProps & { period: FiscalPeriod }>) {
  const formId = useId()
  const { form, askToReopen } = mutations
  const [reason, setReason] = useState('')
  const [hours, setHours] = useState(USUAL_HOURS)

  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (form.busy) return
    const problem = reasonProblem(reason)
    if (problem) return form.refuse(problem)
    askToReopen(period.id, { reason: reason.trim(), hours }, onSaved)
  }

  return (
    <FormPanel
      id={formId}
      title={`Ask to open period ${period.number} again`}
      subtitle="Another person has to approve this. The hours count from when they do."
      submitLabel="Send request"
      form={form}
      blocked={false}
      onClose={onClose}
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        <ErrorNote message={form.error} />
        <fieldset disabled={form.busy} className="space-y-4">
          <Field label="Why it is needed">
            <TextArea rows={3} maxLength={MAX_TEXT} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
          <Field label="For how long">
            <Select value={String(hours)} onChange={(value) => setHours(Number(value))}>
              {HOURS.map((one) => (
                <option key={one} value={one}>
                  {one} hours
                </option>
              ))}
            </Select>
          </Field>
        </fieldset>
      </form>
    </FormPanel>
  )
}
