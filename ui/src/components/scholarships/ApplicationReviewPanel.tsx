import { useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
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
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { RadioGroup } from '@/components/ui/Toggles'

const verdicts: readonly Verdict[] = ['Award', 'Decline']
const outcomes: readonly Outcome[] = ['Approved', 'Declined']
import { Select } from '@/components/ui/Select'
import { useAddTeamMember } from '@/components/team/useAddTeamMember'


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
  // A reviewer missing from the team is added from the select's inline section.
  // Called before the early return below, since hooks must run on every render.
  const addReviewer = useAddTeamMember({ current: reviewer, choose: setReviewer, by: 'name' })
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
  const chosenReviewer = people.includes(reviewer) ? reviewer : people[0]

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
      <TextArea rows={2} value={note} onChange={(e) => setNote(e.target.value)} />
    </label>
  )

  return (
    <SidePanel
      open
      onClose={onClose}
      title={`${row.graduate}, ${row.cycle}`}
      subtitle={`${row.id} · revision ${currentRevision(c)}`}
      footer={<Button type="button" onClick={onClose}>Close</Button>}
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
            <div>
              <div className="flex gap-2">
                <Select
                  aria-label="Reviewer"
                  value={chosenReviewer}
                  onChange={(v) => setReviewer(v)}
                  onCreate={addReviewer.onCreate}
                  createLabel={addReviewer.createLabel}
                >
                  {people.map((p) => (
                    <option key={p}>{p}</option>
                  ))}
                </Select>
                <Button type="button" disabled={busy} onClick={() => void run((v) => assignApplicationReviewer(row.id, v, chosenReviewer))}>
                  Assign
                </Button>
              </div>
              {addReviewer.section}
              {addReviewer.note}
            </div>
          )}
        </Section>
        {canRecommend && (
          <Section title="Your recommendation">
            <RadioGroup name="verdict" legend="Verdict" hideLegend options={verdicts} value={verdict} onChange={setVerdict} />
            {noteField('Note')}
            <Button type="button" variant="primary" disabled={busy} onClick={() => void run((v) => recommendOnApplication(row.id, v, verdict, note))}>
              Record recommendation
            </Button>
          </Section>
        )}
        {c.state === 'Decision Ready' && (
          <Section title="Decision">
            <RadioGroup name="outcome" legend="Outcome" hideLegend options={outcomes} value={outcome} onChange={setOutcome} />
            {noteField('Reason')}
            <Button type="button" variant="primary" disabled={busy} onClick={() => void run((v) => decideApplication(row.id, v, outcome, note))}>
              Record decision
            </Button>
          </Section>
        )}
        {c.state === 'Approved' && liveAward && (
          <Section title="Award">
            <Select aria-label="Award state" value={awardChoice} onChange={(v) => setAwardTo(v as AwardState)}>
              {nextAwards.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </Select>
            {noteField('Reason for the award change')}
            <Button type="button" disabled={busy} onClick={() => void run((v) => changeApplicationAward(row.id, v, awardChoice, note))}>
              Change award
            </Button>
          </Section>
        )}
        {(c.state === 'Approved' || c.state === 'Declined') && (
          <Section title="Reconsideration">
            <p className="text-xs text-ink-soft">Reopens review on a new revision. A live award is held until the new decision.</p>
            <label className="block space-y-1">
              <span className="text-xs text-ink-soft">Reason for reconsideration</span>
              <TextArea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
            <Button type="button" disabled={busy} onClick={() => void run((v) => reconsiderApplication(row.id, v, reason))}>
              Reconsider
            </Button>
          </Section>
        )}
      </div>
    </SidePanel>
  )
}
