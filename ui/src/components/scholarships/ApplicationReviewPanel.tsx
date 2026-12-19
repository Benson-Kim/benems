import { useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import { StatusPill } from '@/components/ui/StatusPill'
import { UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/mockStore'
import { signedInUser } from '@/lib/session'
import { currentMembers } from '@/lib/teamMembers'
import { awardState, currentRecommendations, currentRevision, type Outcome, type Verdict } from '@/lib/scholarshipCase'
import {
  applicationCase,
  applicationStateStyles,
  assignApplicationReviewer,
  awardStateStyles,
  changeApplicationAward,
  decideApplication,
  reconsiderApplication,
  recommendOnApplication,
  type AwardState,
  type ScholarshipApplicationRow,
} from '@/lib/scholarships'

const inputClass =
  'w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-action focus:outline-none'

const awardStates = Object.keys(awardStateStyles) as AwardState[]

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2 rounded-lg border border-line p-3">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {children}
    </section>
  )
}

export function ApplicationReviewPanel({ application, onClose }: { application: ScholarshipApplicationRow; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [row, setRow] = useState(application)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [reviewer, setReviewer] = useState(signedInUser.name)
  const [verdict, setVerdict] = useState<Verdict>('Award')
  const [outcome, setOutcome] = useState<Outcome>('Approved')
  const [awardTo, setAwardTo] = useState<AwardState>('Active')
  const [note, setNote] = useState('')
  const [reason, setReason] = useState('')
  const c = applicationCase(row.id)
  if (!c) return null

  const done = new Set(currentRecommendations(c).map((r) => r.reviewer))
  const closed = ['Approved', 'Declined', 'Withdrawn'].includes(c.state)
  const canRecommend = (c.state === 'Submitted' || c.state === 'Under Review') && c.reviewers.includes(signedInUser.name) && !done.has(signedInUser.name)
  const award = awardState(c)
  const liveAward = award === 'Pending Activation' || award === 'Active' || award === 'On Hold'
  const nextAwards = awardStates.filter((s) => s !== award)
  const awardChoice = nextAwards.includes(awardTo) ? awardTo : nextAwards[0]
  const people = [...new Set([signedInUser.name, ...currentMembers().map((m) => m.name)])].filter((n) => !c.reviewers.includes(n))

  const run = async (action: (version: number) => Promise<ScholarshipApplicationRow>) => {
    setBusy(true)
    setError(null)
    try {
      setRow(await action(row.version))
      setNote('')
      setReason('')
      void queryClient.invalidateQueries()
    } catch (err) {
      if (err instanceof ConflictError) setError('Someone else changed this application. Close the panel and open it again.')
      else setError(err instanceof UserFacingError ? err.message : 'This change could not be saved. Try again.')
    } finally {
      setBusy(false)
    }
  }

  const noteField = (label: string) => (
    <label className="block space-y-1">
      <span className="text-xs text-ink-soft">{label}</span>
      <textarea className={inputClass} rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
    </label>
  )

  return (
    <SidePanel
      open
      onClose={onClose}
      title={`${row.graduate}, ${row.cycle}`}
      subtitle={`${row.id} · revision ${currentRevision(c)}`}
      footer={<ModalButton type="button" onClick={onClose}>Close</ModalButton>}
    >
      <div className="space-y-4">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <StatusPill label={c.state} tone={applicationStateStyles[c.state]} />
          {award && <StatusPill label={award} tone={awardStateStyles[award]} />}
          <span className="text-ink-soft">{c.course}</span>
        </div>
        <Section title="Reviewers">
          {c.reviewers.length === 0 ? (
            <p className="text-sm text-ink-soft">No reviewer yet.</p>
          ) : (
            <ul className="space-y-1 text-sm">
              {c.reviewers.map((r) => (
                <li key={r} className="flex justify-between">
                  <span>{r}</span>
                  <span className="text-ink-soft">{done.has(r) ? 'Recommended' : 'Waiting'}</span>
                </li>
              ))}
            </ul>
          )}
          {!closed && people.length > 0 && (
            <div className="flex gap-2">
              <select aria-label="Reviewer" className={inputClass} value={people.includes(reviewer) ? reviewer : people[0]} onChange={(e) => setReviewer(e.target.value)}>
                {people.map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
              <ModalButton type="button" disabled={busy} onClick={() => void run((v) => assignApplicationReviewer(row.id, v, people.includes(reviewer) ? reviewer : people[0]))}>
                Assign
              </ModalButton>
            </div>
          )}
        </Section>
        {canRecommend && (
          <Section title="Your recommendation">
            <select aria-label="Verdict" className={inputClass} value={verdict} onChange={(e) => setVerdict(e.target.value as Verdict)}>
              <option>Award</option>
              <option>Decline</option>
            </select>
            {noteField('Note')}
            <ModalButton type="button" variant="primary" disabled={busy} onClick={() => void run((v) => recommendOnApplication(row.id, v, verdict, note))}>
              Record recommendation
            </ModalButton>
          </Section>
        )}
        {c.state === 'Decision Ready' && (
          <Section title="Decision">
            <select aria-label="Outcome" className={inputClass} value={outcome} onChange={(e) => setOutcome(e.target.value as Outcome)}>
              <option>Approved</option>
              <option>Declined</option>
            </select>
            {noteField('Reason')}
            <ModalButton type="button" variant="primary" disabled={busy} onClick={() => void run((v) => decideApplication(row.id, v, outcome, note))}>
              Record decision
            </ModalButton>
          </Section>
        )}
        {c.state === 'Approved' && liveAward && (
          <Section title="Award">
            <select aria-label="Award state" className={inputClass} value={awardChoice} onChange={(e) => setAwardTo(e.target.value as AwardState)}>
              {nextAwards.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
            {noteField('Reason for the award change')}
            <ModalButton type="button" disabled={busy} onClick={() => void run((v) => changeApplicationAward(row.id, v, awardChoice, note))}>
              Change award
            </ModalButton>
          </Section>
        )}
        {(c.state === 'Approved' || c.state === 'Declined') && (
          <Section title="Reconsideration">
            <p className="text-xs text-ink-soft">Reopens review on a new revision. A live award is held until the new decision.</p>
            <label className="block space-y-1">
              <span className="text-xs text-ink-soft">Reason for reconsideration</span>
              <textarea className={inputClass} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
            <ModalButton type="button" disabled={busy} onClick={() => void run((v) => reconsiderApplication(row.id, v, reason))}>
              Reconsider
            </ModalButton>
          </Section>
        )}
      </div>
    </SidePanel>
  )
}
