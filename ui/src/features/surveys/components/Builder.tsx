import { useEffect, useState } from 'react'
import { Eye, Library, Plus } from 'lucide-react'
import { LeaveDialog } from '@/components/records/LeaveDialog'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Button } from '@/components/ui/Button'
import type { Definition, Instrument } from '../api/types'
import { useBuilder } from '../hooks/useBuilder'
import { useDefinitionCheck } from '../hooks/useDefinitionCheck'
import { useLeaveGuard } from '../hooks/useLeaveGuard'
import { useInstrumentMutations } from '../hooks/useSurveysWrite'
import { confirmDiscard, confirmPublish } from '../model/confirmations'
import { blankQuestion, conditionOn, freeId } from '../model/drafts'
import { LIMITS } from '../model/enums'
import { BankPickerDrawer } from './BankPickerDrawer'
import { IntroductionField } from './IntroductionField'
import { LogicMap } from './LogicMap'
import { ErrorNote, Panel, SavedNote, TextField } from './parts'
import { PreviewDrawer } from './PreviewDrawer'
import { QuestionEditorDrawer } from './QuestionEditorDrawer'
import { QuestionList } from './QuestionList'

interface Props {
  instrument: Instrument
  definition: Definition
  /** Whether this text is an unpublished draft. Changing any other version starts a draft from it. */
  isDraft: boolean
  /** Shows what the server holds in place of this text, once it is newer than the version given. */
  onReload: (version: number) => void
  /** Told whether there is work here that is not saved. */
  onDirty: (isDirty: boolean) => void
}

const confirmations = { publish: confirmPublish, discard: confirmDiscard }
/** On a phone the bar has room for the icon only. */
const shortClass = 'max-sm:px-2.5'
type Step = keyof typeof confirmations
type Open = { kind: 'new' } | { kind: 'edit'; id: string } | { kind: 'bank' } | { kind: 'preview' }

export function Builder({ instrument, definition: saved, isDraft, onReload, onDirty }: Readonly<Props>) {
  const builder = useBuilder(instrument, saved)
  const { definition, isDirty, version, problems: shape } = builder
  const guard = useLeaveGuard(isDirty)
  const { form, saveDraft, publish, discardDraft } = useInstrumentMutations()
  const { check, busy: isChecking, result } = useDefinitionCheck(definition)
  const [open, setOpen] = useState<Open | null>(null)
  const [step, setStep] = useState<Step | null>(null)
  const [note, setNote] = useState<string | null>(null)
  // The server finds the same faults in the wiring, and more.
  const problems = result?.problems.length ? result.problems : shape
  const isFull = definition.questions.length >= LIMITS.questions
  const settled = isDraft ? 'Draft, saved.' : 'Any change starts a new draft.'
  const ref = { id: instrument.id, version }
  const general = problems.filter(({ question_id }) => !definition.questions.some(({ id }) => id === question_id))

  useEffect(() => {
    onDirty(isDirty)
    return () => onDirty(false)
  }, [isDirty, onDirty])

  const save = () => {
    setNote(null)
    if (!definition.title.trim()) return form.refuse('Give the survey a title.')
    if (definition.steps.some(({ title }) => !title.trim())) return form.refuse('Give every step a title.')
    saveDraft(ref, definition, (record) => {
      builder.markSaved(record, definition)
      setNote('The draft is saved.')
    })
  }
  const askToPublish = async () => {
    setNote(null)
    form.clear()
    if (await check()) setStep('publish')
  }
  const confirm = () => {
    const done = () => {
      setStep(null)
      onReload(version)
    }
    if (step === 'publish') publish(ref, done)
    else discardDraft(ref, done)
  }

  const edited = open?.kind === 'edit' ? definition.questions.findIndex(({ id }) => id === open.id) : -1
  const upTo = (count: number) => definition.questions.slice(0, count).map((question, index) => ({ question, number: index + 1 }))
  const close = () => setOpen(null)

  return (
    <div className="space-y-4">
      <div className="-top-4 z-10 flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface px-4 py-2.5 sm:-top-6 tall:sticky">
        <div className="mr-auto min-w-0 max-sm:basis-full sm:flex-1 sm:basis-20">
          <h2 className="text-sm font-semibold text-ink">{`Questions (${definition.questions.length})`}</h2>
          <p role="status" className="text-xs text-ink-soft">
            {isDirty ? 'Changes not saved.' : settled}
          </p>
        </div>
        <Button className={shortClass} disabled={isFull} onClick={() => setOpen({ kind: 'bank' })}>
          <Library aria-hidden="true" />
          <span className="max-sm:sr-only">From the bank</span>
        </Button>
        <Button className={shortClass} disabled={isFull} onClick={() => setOpen({ kind: 'new' })}>
          <Plus aria-hidden="true" />
          <span className="max-sm:sr-only">New question</span>
        </Button>
        <Button onClick={() => setOpen({ kind: 'preview' })}>
          <Eye className="size-4" aria-hidden="true" />
          Try it
        </Button>
        <Button disabled={isChecking} onClick={() => void check()}>
          {isChecking ? 'Checking…' : 'Check'}
        </Button>
        <Button variant="primary" disabled={form.busy || !isDirty} onClick={save}>
          {form.busy && !step ? 'Saving…' : 'Save draft'}
        </Button>
        {isDraft && (
          <>
            <Button disabled={form.busy || isChecking || isDirty} onClick={() => void askToPublish()}>
              Publish
            </Button>
            {instrument.versions.length > 1 && (
              <Button disabled={form.busy} onClick={() => setStep('discard')}>
                Discard draft
              </Button>
            )}
          </>
        )}
      </div>
      <SavedNote message={isDirty ? null : note} />
      <ErrorNote message={step ? null : (form.error ?? result?.error ?? null)} />
      {form.isOutdated && !step && (
        <Button size="sm" onClick={() => onReload(version)}>
          Load the latest and drop my changes
        </Button>
      )}
      {result && !result.error && !result.problems.length && <SavedNote message="Nothing stands in the way of publishing." />}
      <ErrorNote message={general.map(({ message }) => message).join(' ') || null} />

      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
        <Panel title="What people read and answer">
          <TextField label="Title" value={definition.title} maxLength={LIMITS.title} onChange={(title) => builder.describe({ title })} />
          <IntroductionField value={definition.introduction} onChange={(introduction) => builder.describe({ introduction })} />
          <QuestionList builder={builder} problems={problems} canEdit onOpen={(id) => setOpen({ kind: 'edit', id })} />
        </Panel>
        <Panel title="How questions lead to each other">
          <LogicMap definition={definition} problems={problems} onOpen={(id) => setOpen({ kind: 'edit', id })} />
        </Panel>
      </div>

      {open?.kind === 'new' && (
        <QuestionEditorDrawer
          title="New question"
          isNew
          question={blankQuestion(
            'single_select',
            freeId(
              'q',
              definition.questions.map(({ id }) => id),
            ),
          )}
          condition={null}
          earlier={upTo(definition.questions.length)}
          saveLabel="Add question"
          onClose={close}
          onSave={(question, condition) => {
            builder.add(question, condition)
            close()
          }}
        />
      )}
      {edited >= 0 && (
        <QuestionEditorDrawer
          title={`Question ${edited + 1}`}
          isNew={false}
          question={definition.questions[edited]}
          condition={conditionOn(definition, definition.questions[edited].id)}
          earlier={upTo(edited)}
          saveLabel="Done"
          onClose={close}
          onSave={(question, condition) => {
            builder.change(question, condition)
            close()
          }}
        />
      )}
      {open?.kind === 'bank' && <BankPickerDrawer isFull={isFull} onClose={close} onPick={(question) => builder.add(question)} />}
      {open?.kind === 'preview' && <PreviewDrawer definition={definition} onClose={close} />}
      <ConfirmActionDialog
        asking={step && confirmations[step](instrument)}
        form={form}
        onConfirm={confirm}
        onClose={() => {
          setStep(null)
          form.clear()
        }}
      />
      <LeaveDialog open={guard.isAsking} loses="Your changes to this survey have not been saved, and leaving loses them." onStay={guard.stay} onLeave={guard.leave} />
      {form.modal}
    </div>
  )
}
