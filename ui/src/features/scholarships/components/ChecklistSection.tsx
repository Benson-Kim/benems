import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { ApplicationDetail, ChecklistItem } from '../api/types'
import { useApplicationMutations } from '../hooks/useApplicationMutations'
import { CHECKLIST_STATUSES, checklistLabel, checklistStatuses, type ChecklistStatus } from '../model/enums'
import { evidenceProblem, firstProblem, MAX_EVIDENCE, MAX_REASON, reasonProblem } from '../model/validation'
import { canEditChecklist } from '../model/viewModels'
import { ErrorNote, Section, TextField } from './parts'

function ItemForm({ detail, item, onDone }: Readonly<{ detail: ApplicationDetail; item: ChecklistItem; onDone: () => void }>) {
  const form = useApplicationMutations(detail, 'change the checklist')
  // Only what this person touched is kept over a reload, so a colleague's change to the rest is never undone.
  const [draft, setDraft] = useState<{ status?: ChecklistStatus; evidence?: string }>({})
  const { status = item.status, evidence = item.evidence_ref } = draft
  const [note, setNote] = useState('')
  const isSame = status === item.status && evidence.trim() === item.evidence_ref

  const submit = () => {
    const problem = firstProblem(evidenceProblem(evidence), reasonProblem(note, 'the note'))
    if (problem) {
      form.refuse(problem)
      return
    }
    form.revise({ checklist: [{ item_key: item.item_key, status, evidence_ref: evidence.trim() }], summary: note.trim() }, onDone)
  }

  return (
    <form
      noValidate
      aria-label={`Change ${checklistLabel(item.item_key)}`}
      className="mt-2 space-y-3 rounded-lg bg-surface-muted p-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <ErrorNote message={form.error} />
      <label className="block space-y-1.5">
        <span className={labelClass}>Status</span>
        <Select value={status} disabled={form.busy} onChange={(value) => setDraft({ ...draft, status: value as ChecklistStatus })}>
          {CHECKLIST_STATUSES.map((option) => (
            <option key={option} value={option}>
              {checklistStatuses[option].label}
            </option>
          ))}
        </Select>
      </label>
      <label className="block space-y-1.5">
        <span className={labelClass}>Where the evidence is kept</span>
        <input className={inputClass} value={evidence} maxLength={MAX_EVIDENCE} disabled={form.busy} onChange={(e) => setDraft({ ...draft, evidence: e.target.value })} />
      </label>
      <TextField label="Note for the case history" value={note} onChange={setNote} maxLength={MAX_REASON} rows={2} disabled={form.busy} />
      {item.is_required && detail.reviews.some((review) => review.is_current) && (
        <p className="text-xs text-ink-soft">Changing a required item means reviewers must recommend again.</p>
      )}
      <div className="flex justify-end gap-2">
        <Button size="sm" disabled={form.busy} onClick={onDone}>
          Cancel
        </Button>
        <Button size="sm" type="submit" variant="primary" disabled={form.busy || isSame}>
          {form.busy ? 'Saving…' : 'Save item'}
        </Button>
      </div>
      {form.modal}
    </form>
  )
}

export function ChecklistSection({ detail }: Readonly<{ detail: ApplicationDetail }>) {
  const [editing, setEditing] = useState<string | null>(null)
  const canEdit = canEditChecklist(detail)
  return (
    <Section title="Checklist">
      {detail.checklist.length === 0 && <p className="text-sm text-ink-soft">This cycle has no checklist.</p>}
      <ul className="space-y-3">
        {detail.checklist.map((item) => (
          <li key={item.item_key} className="text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-ink">
                {checklistLabel(item.item_key)}
                {!item.is_required && <span className="text-ink-soft"> (optional)</span>}
              </span>
              <span className="flex items-center gap-2">
                <StatusPill label={checklistStatuses[item.status].label} tone={checklistStatuses[item.status].tone} />
                {canEdit && editing !== item.item_key && (
                  <Button size="sm" aria-label={`Change ${checklistLabel(item.item_key)}`} onClick={() => setEditing(item.item_key)}>
                    Change
                  </Button>
                )}
              </span>
            </div>
            {(item.verified_by_name || item.evidence_ref) && (
              <p className="text-xs break-words text-ink-soft">
                {item.verified_by_name && `${item.verified_by_name}${item.verified_at ? `, ${formatDate(item.verified_at)}` : ''}`}
                {item.verified_by_name && item.evidence_ref && ' · '}
                {item.evidence_ref}
              </p>
            )}
            {canEdit && editing === item.item_key && <ItemForm detail={detail} item={item} onDone={() => setEditing(null)} />}
          </li>
        ))}
      </ul>
    </Section>
  )
}
