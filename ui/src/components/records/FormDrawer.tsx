import { Fragment, useId, useState, type ReactNode, type SubmitEvent } from 'react'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { EditNotice, ErrorNote } from './parts'
import type { DraftForm } from './useDraft'
import type { FormWrite } from './useWrite'

interface Props {
  title: string
  subtitle?: string
  width?: string
  submitLabel: string
  form: FormWrite
  /** Present when the form edits a record somebody else could change meanwhile. */
  edit?: DraftForm
  /** Shown in place of the form once the record is no longer open to this person. */
  closed?: string | null
  isReady?: boolean
  onSubmit: () => void
  onClose: () => void
  children: ReactNode
}

/** The frame of every form here: it stays open until the save is answered, and shows a refusal and the step-up check itself. */
export function FormDrawer({ title, subtitle, width, submitLabel, form, edit, closed = null, isReady = true, onSubmit, onClose, children }: Readonly<Props>) {
  const formId = useId()
  // The same refusal twice is still an answer to the second try, so the note is made again and comes into view
  const [tries, setTries] = useState(0)
  const isBlocked = form.busy || !isReady || closed !== null || Boolean(edit?.overlap)
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (isBlocked) return
    setTries((n) => n + 1)
    onSubmit()
  }
  return (
    <SidePanel
      open
      onClose={() => !form.busy && onClose()}
      title={title}
      subtitle={subtitle}
      width={width}
      footer={
        <>
          <Button disabled={form.busy} onClick={onClose}>
            Close
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={isBlocked}>
            {form.busy ? 'Saving…' : submitLabel}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate onSubmit={submit} className="space-y-4">
        {closed !== null && <ErrorNote message={closed} />}
        {/* While saving, a newer version is most likely this very save coming back */}
        {closed === null && <Fragment key={tries}>{edit && !form.busy ? <EditNotice edit={edit} form={form} /> : <ErrorNote message={form.error} />}</Fragment>}
        {closed === null && (
          <fieldset disabled={form.busy} className="space-y-4">
            {children}
          </fieldset>
        )}
      </form>
      {form.modal}
    </SidePanel>
  )
}
