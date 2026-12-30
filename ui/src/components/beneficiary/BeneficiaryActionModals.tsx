import { useEffect, useId, useRef, useState } from 'react'
import { Button } from '@/components/ui/Button'
import { DateField } from '@/components/ui/DateField'
import { Modal } from '@/components/ui/Modal'
import { Select } from '@/components/ui/Select'
import { SidePanel } from '@/components/ui/SidePanel'
import { TextArea } from '@/components/ui/TextArea'
import { useKept } from '@/components/ui/usePresence'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { orgTodayIso } from '@/lib/dates'
import { documentDetails, downloadAs } from '@/lib/download'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { Doc } from '@/lib/types'

const nextLevelSuggestion = (level: string): string => {
  const formMatch = /^Form\s+([1-3])$/i.exec(level.trim())
  if (formMatch) return `Form ${Number(formMatch[1]) + 1}`
  return level
}

export function ViewDocumentPanel({
  doc,
  onClose,
}: Readonly<{
  doc: Doc | null
  onClose: () => void
}>) {
  const shown = useKept(doc)
  const user = useSignedInUser()
  const canExport = can(user, 'export.request')
  const stepUp = useStepUpGate('download these document details')
  const downloadPdf = () => {
    if (!doc) return
    stepUp.requireStepUp(() => downloadAs(documentDetails(doc), 'pdf'))
  }

  return (
    <SidePanel
      open={doc !== null}
      onClose={onClose}
      title={shown?.name ?? 'Document'}
      subtitle={shown ? `${shown.category} · ${shown.size}` : undefined}
      footer={
        shown && (
          <div className="flex justify-end gap-2">
            {canExport && <Button type="button" disabled={!doc} onClick={downloadPdf}>Download PDF</Button>}
            <Button type="button" onClick={onClose}>Close</Button>
            {stepUp.modal}
          </div>
        )
      }
    >
      {shown && (
        <dl className="space-y-3 text-sm">
          <div>
            <dt className={labelClass}>Document name</dt>
            <dd className="font-medium text-ink">{shown.name}</dd>
          </div>
          <div>
            <dt className={labelClass}>Category</dt>
            <dd className="text-ink">{shown.category}</dd>
          </div>
          <div>
            <dt className={labelClass}>Uploaded by</dt>
            <dd className="text-ink">{shown.uploadedBy}</dd>
          </div>
          <div>
            <dt className={labelClass}>Upload date</dt>
            <dd className="text-ink">{shown.date}</dd>
          </div>
          <div>
            <dt className={labelClass}>File size</dt>
            <dd className="text-ink">{shown.size}</dd>
          </div>
          <p className="rounded-lg bg-surface-muted px-3 py-2 text-xs text-ink-soft">
            Private file preview will stream from authorized storage once the backend document endpoint is connected.
          </p>
        </dl>
      )}
    </SidePanel>
  )
}

export function RenameDocumentModal({
  doc,
  onClose,
  onRename,
}: Readonly<{
  doc: Doc | null
  onClose: () => void
  onRename: (doc: Doc, nextName: string) => void
}>) {
  const inputId = useId()
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)

  const docKey = doc ? `${doc.id}:${doc.name}` : ''
  const [prevDocKey, setPrevDocKey] = useState(docKey)
  if (docKey !== prevDocKey) {
    setPrevDocKey(docKey)
    if (doc) {
      setName(doc.name)
      setError(null)
    }
  }

  const submit = () => {
    if (!doc) return
    const trimmed = name.trim()
    if (!trimmed) {
      setError('Enter a document name.')
      return
    }
    if (trimmed === doc.name.trim()) {
      setError('Enter a different document name.')
      return
    }
    onRename(doc, trimmed)
  }

  return (
    <Modal
      open={doc !== null}
      onClose={onClose}
      title="Rename document"
      size="sm"
      footer={
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="primary" disabled={!doc} onClick={submit}>Save name</Button>
        </div>
      }
    >
      <div className="space-y-2">
        <label htmlFor={inputId} className={labelClass}>New name</label>
        <input
          id={inputId}
          maxLength={160}
          className={inputClass}
          value={name}
          aria-invalid={error !== null}
          aria-describedby={error ? `${inputId}-error` : undefined}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              submit()
            }
          }}
          onChange={(e) => {
            setName(e.target.value)
            if (error) setError(null)
          }}
        />
        {error && <p id={`${inputId}-error`} role="alert" className="text-xs text-danger">{error}</p>}
      </div>
    </Modal>
  )
}

export function TransferSchoolModal({
  open,
  busy = false,
  beneficiaryName,
  currentSchool,
  onClose,
  onTransfer,
}: Readonly<{
  open: boolean
  busy?: boolean
  beneficiaryName: string
  currentSchool: string
  onClose: () => void
  onTransfer: (school: string, effectiveDate: string, reason: string) => void
}>) {
  const fieldPrefix = useId()
  const submittedRef = useRef(false)
  useEffect(() => {
    submittedRef.current = false
  }, [open])
  const [school, setSchool] = useState('')
  const [effectiveDate, setEffectiveDate] = useState(() => orgTodayIso())
  const [isDateHeld, setIsDateHeld] = useState(false)
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)

  const [prevOpen, setPrevOpen] = useState(open)
  if (open !== prevOpen) {
    setPrevOpen(open)
    if (open) {
      setSchool('')
      setEffectiveDate(orgTodayIso())
      setReason('')
      setError(null)
    }
  }

  const submit = () => {
    if (!open || busy || submittedRef.current) return
    const trimmedSchool = school.trim()
    const trimmedReason = reason.trim()
    if (!trimmedSchool) return setError('Enter the destination school.')
    if (trimmedSchool.toLowerCase() === currentSchool.trim().toLowerCase()) return setError('Choose a different school than the current one.')
    if (!effectiveDate) return setError('Enter the effective transfer date.')
    if (!trimmedReason) return setError('Give a reason for this school transfer.')
    submittedRef.current = true
    onTransfer(trimmedSchool, effectiveDate, trimmedReason)
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Transfer school"
      size="md"
      footer={
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="primary" disabled={!open || busy || isDateHeld} onClick={submit}>Record transfer</Button>
        </div>
      }
    >
      <div className="space-y-3">
        <p className="text-xs text-ink-soft">
          Moving <strong className="text-ink">{beneficiaryName}</strong> from {currentSchool}. Prior enrolment history stays preserved once backed by the server.
        </p>
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-school`} className={labelClass}>New school</label>
          <input id={`${fieldPrefix}-school`} maxLength={160} className={inputClass} value={school} onChange={(e) => { setSchool(e.target.value); if (error) setError(null) }} placeholder="e.g. Kaaga Girls High School" />
        </div>
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-date`} className={labelClass}>Effective date</label>
          <DateField id={`${fieldPrefix}-date`} aria-label="Effective date" value={effectiveDate} onHeld={setIsDateHeld} onChange={(iso) => { setEffectiveDate(iso); if (error) setError(null) }} />
        </div>
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-reason`} className={labelClass}>Reason</label>
          <TextArea id={`${fieldPrefix}-reason`} rows={3} maxLength={500} value={reason} onChange={(e) => { setReason(e.target.value); if (error) setError(null) }} placeholder="Why is this learner transferring?" />
        </div>
        {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      </div>
    </Modal>
  )
}

export function PromoteLevelModal({
  open,
  busy = false,
  beneficiaryName,
  currentLevel,
  onClose,
  onPromote,
}: Readonly<{
  open: boolean
  busy?: boolean
  beneficiaryName: string
  currentLevel: string
  onClose: () => void
  onPromote: (nextLevel: string, reason: string) => void
}>) {
  const fieldPrefix = useId()
  const submittedRef = useRef(false)
  useEffect(() => {
    submittedRef.current = false
  }, [open])
  const [nextLevel, setNextLevel] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)

  const [prevKey, setPrevKey] = useState(`${open}:${currentLevel}`)
  const nextKey = `${open}:${currentLevel}`
  if (nextKey !== prevKey) {
    setPrevKey(nextKey)
    if (open) {
      setNextLevel(nextLevelSuggestion(currentLevel))
      setReason('')
      setError(null)
    }
  }

  const submit = () => {
    if (!open || busy || submittedRef.current) return
    const trimmedLevel = nextLevel.trim()
    if (!trimmedLevel) return setError('Enter the new form or level.')
    if (trimmedLevel.toLowerCase() === currentLevel.trim().toLowerCase()) return setError('Enter a different level than the current one.')
    submittedRef.current = true
    onPromote(trimmedLevel, reason.trim() || 'Annual promotion')
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Promote to next form"
      size="sm"
      footer={
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="primary" disabled={!open || busy} onClick={submit}>Promote</Button>
        </div>
      }
    >
      <div className="space-y-3">
        <p className="text-xs text-ink-soft">
          Current level for <strong className="text-ink">{beneficiaryName}</strong>: {currentLevel}.
        </p>
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-level`} className={labelClass}>New form / level</label>
          <input id={`${fieldPrefix}-level`} maxLength={80} className={inputClass} value={nextLevel} onChange={(e) => { setNextLevel(e.target.value); if (error) setError(null) }} />
        </div>
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-reason`} className={labelClass}>Note (optional)</label>
          <TextArea id={`${fieldPrefix}-reason`} rows={2} maxLength={500} value={reason} onChange={(e) => { setReason(e.target.value); if (error) setError(null) }} placeholder="e.g. Term 1 2027 promotion" />
        </div>
        {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      </div>
    </Modal>
  )
}

export type ContactKind = 'call' | 'visit'

export function LogContactModal({
  kind,
  busy = false,
  beneficiaryName,
  onClose,
  onSave,
}: Readonly<{
  kind: ContactKind | null
  busy?: boolean
  beneficiaryName: string
  onClose: () => void
  onSave: (entry: { kind: ContactKind; date: string; outcome: string; successful: boolean; summary: string }) => void
}>) {
  const shownKind = useKept(kind)
  const submittedRef = useRef(false)
  useEffect(() => {
    submittedRef.current = false
  }, [kind])
  const fieldPrefix = useId()
  const [date, setDate] = useState(() => orgTodayIso())
  const [isDateHeld, setIsDateHeld] = useState(false)
  const [outcome, setOutcome] = useState('Answered')
  const [summary, setSummary] = useState('')
  const [error, setError] = useState<string | null>(null)

  const [prevKind, setPrevKind] = useState(kind)
  if (kind !== prevKind) {
    setPrevKind(kind)
    if (kind) {
      setDate(orgTodayIso())
      setOutcome(kind === 'call' ? 'Answered' : 'Completed visit')
      setSummary('')
      setError(null)
    }
  }

  const submit = () => {
    if (!kind || busy || submittedRef.current) return
    if (!date) return setError('Enter the date.')
    if (date > orgTodayIso()) return setError('Contact date cannot be in the future.')
    if (!summary.trim()) return setError('Add a short summary of the contact.')
    submittedRef.current = true
    const successful = kind === 'visit' ? outcome === 'Completed visit' : outcome === 'Answered'
    onSave({ kind, date, outcome, successful, summary: summary.trim() })
  }

  return (
    <Modal
      open={kind !== null}
      onClose={onClose}
      title={shownKind === 'visit' ? 'Log school visit' : 'Log phone call'}
      size="md"
      footer={
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="primary" disabled={!kind || busy || isDateHeld} onClick={submit}>Save log</Button>
        </div>
      }
    >
      <div className="space-y-3">
        <p className="text-xs text-ink-soft">
          Recording {shownKind === 'visit' ? 'a school visit' : 'a call'} for <strong className="text-ink">{beneficiaryName}</strong>. Unanswered attempts do not overwrite the latest successful contact date.
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <label htmlFor={`${fieldPrefix}-date`} className={labelClass}>Date</label>
            <DateField id={`${fieldPrefix}-date`} aria-label="Date" max={orgTodayIso()} value={date} onHeld={setIsDateHeld} onChange={(iso) => { setDate(iso); if (error) setError(null) }} />
          </div>
          <div className="space-y-1">
            <label htmlFor={`${fieldPrefix}-outcome`} className={labelClass}>Outcome</label>
            <Select id={`${fieldPrefix}-outcome`} aria-label="Outcome" value={outcome} onChange={setOutcome}>
              {shownKind === 'call' ? (
                <>
                  <option value="Answered">Answered</option>
                  <option value="No answer">No answer</option>
                  <option value="Voicemail">Voicemail</option>
                  <option value="Wrong number">Wrong number</option>
                </>
              ) : (
                <>
                  <option value="Completed visit">Completed visit</option>
                  <option value="Student absent">Student absent</option>
                  <option value="Rescheduled">Rescheduled</option>
                </>
              )}
            </Select>
          </div>
        </div>
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-summary`} className={labelClass}>Summary</label>
          <TextArea id={`${fieldPrefix}-summary`} rows={3} maxLength={500} value={summary} onChange={(e) => { setSummary(e.target.value); if (error) setError(null) }} placeholder="Key points and next follow-up..." />
        </div>
        {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      </div>
    </Modal>
  )
}

export type MessageChannel = 'sms' | 'email'

export function SendMessageModal({
  channel,
  beneficiaryName,
  onClose,
  onSend,
}: Readonly<{
  channel: MessageChannel | null
  beneficiaryName: string
  onClose: () => void
  onSend: (payload: { channel: MessageChannel; subject: string; body: string }) => void
}>) {
  const shownChannel = useKept(channel)
  const fieldPrefix = useId()
  const [subject, setSubject] = useState('')
  const [body, setBody] = useState('')
  const [error, setError] = useState<string | null>(null)

  const [prevChannel, setPrevChannel] = useState(channel)
  if (channel !== prevChannel) {
    setPrevChannel(channel)
    if (channel) {
      setSubject('')
      setBody('')
      setError(null)
    }
  }

  const submit = () => {
    if (!channel) return
    if (channel === 'email' && !subject.trim()) return setError('Enter an email subject.')
    if (!body.trim()) return setError('Enter a message.')
    onSend({ channel, subject: subject.trim(), body: body.trim() })
  }

  return (
    <Modal
      open={channel !== null}
      onClose={onClose}
      title={shownChannel === 'email' ? `Send email to ${beneficiaryName}` : `Send SMS to ${beneficiaryName}`}
      size="md"
      footer={
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="primary" disabled={!channel} onClick={submit}>
            {shownChannel === 'email' ? 'Queue email' : 'Queue SMS'}
          </Button>
        </div>
      }
    >
      <div className="space-y-3">
        {shownChannel === 'email' && (
          <div className="space-y-1">
            <label htmlFor={`${fieldPrefix}-subject`} className={labelClass}>Subject</label>
            <input id={`${fieldPrefix}-subject`} maxLength={200} className={inputClass} value={subject} onChange={(e) => { setSubject(e.target.value); if (error) setError(null) }} placeholder="e.g. Term 1 check-in" />
          </div>
        )}
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-body`} className={labelClass}>Message</label>
          <TextArea
            id={`${fieldPrefix}-body`}
            rows={4}
            maxLength={shownChannel === 'sms' ? 480 : 4000}
            value={body}
            onChange={(e) => {
              setBody(e.target.value)
              if (error) setError(null)
            }}
            placeholder={shownChannel === 'sms' ? 'Keep SMS concise (no sensitive details).' : 'Write your message...'}
          />
        </div>
        <p className="rounded-lg bg-surface-muted px-3 py-2 text-xs text-ink-soft">
          The message is recorded here as a request to send. Nothing is delivered from this page yet.
        </p>
        {error && <p role="alert" className="text-xs text-danger">{error}</p>}
      </div>
    </Modal>
  )
}

export function MergeDuplicateModal({
  open,
  beneficiaryId,
  beneficiaryName,
  busy = false,
  refusal,
  onClose,
  onSubmit,
}: Readonly<{
  open: boolean
  beneficiaryId: string
  beneficiaryName: string
  onClose: () => void
  busy?: boolean
  refusal?: string | null
  /** Resolves to false when the request was refused, so that it can be sent again. */
  onSubmit: (duplicateId: string, reason: string) => Promise<boolean>
}>) {
  const fieldPrefix = useId()
  const [duplicateId, setDuplicateId] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<string | null>(null)

  const [prevOpen, setPrevOpen] = useState(open)
  // Each opening is one request: a second click in the same frame must not record a second merge
  const [opening, setOpening] = useState(0)
  const submittedFor = useRef(-1)
  if (open !== prevOpen) {
    setPrevOpen(open)
    if (open) {
      setDuplicateId('')
      setReason('')
      setError(null)
      setOpening((n) => n + 1)
    }
  }

  const submit = () => {
    if (submittedFor.current === opening) return
    const id = duplicateId.trim().toUpperCase()
    if (!id) return setError('Enter the duplicate beneficiary ID.')
    if (!/^[A-Z0-9-]+$/.test(id)) return setError('Enter a valid beneficiary ID using letters, numbers, and hyphens.')
    if (id === beneficiaryId.toUpperCase()) return setError('Choose a different beneficiary ID.')
    if (!reason.trim()) return setError('Explain why these records are the same person.')
    submittedFor.current = opening
    void onSubmit(id, reason.trim()).then((sent) => {
      if (!sent) submittedFor.current = -1
    })
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Merge duplicate record"
      size="md"
      footer={
        <div className="flex justify-end gap-2">
          <Button type="button" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="danger" disabled={busy} onClick={submit}>Request steward merge</Button>
        </div>
      }
    >
      <div className="space-y-3">
        <p className="text-xs text-ink-soft">
          Requesting a merge with <strong className="text-ink">{beneficiaryName}</strong> ({beneficiaryId}). Nothing is deleted automatically—a records steward reviews linked cases, documents, and school history first.
        </p>
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-dup-id`} className={labelClass}>Duplicate beneficiary ID</label>
          <input id={`${fieldPrefix}-dup-id`} maxLength={40} autoComplete="off" spellCheck={false} className={inputClass} value={duplicateId} onChange={(e) => { setDuplicateId(e.target.value); if (error) setError(null) }} placeholder="e.g. BEN-2024-000112" />
        </div>
        <div className="space-y-1">
          <label htmlFor={`${fieldPrefix}-reason`} className={labelClass}>Evidence / reason</label>
          <TextArea id={`${fieldPrefix}-reason`} rows={3} maxLength={500} value={reason} onChange={(e) => { setReason(e.target.value); if (error) setError(null) }} placeholder="Same KCPE index number, misspelled surname..." />
        </div>
        {(error ?? refusal) && <p role="alert" className="text-xs text-danger">{error ?? refusal}</p>}
      </div>
    </Modal>
  )
}
