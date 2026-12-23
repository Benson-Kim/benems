import { useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { SidePanel } from '@/components/ui/SidePanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { UserFacingError } from '@/lib/errors'
import { ConflictError } from '@/lib/mockStore'
import { can, refusal } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useTeamMembers } from '@/lib/teamMembers'
import { awardState, currentRecommendations, currentRevision, type Outcome, type Verdict } from '@/lib/scholarshipCase'
import {
  useApplicationCase,
  applicationStateStyles,
  assignApplicationReviewer,
  awardStateStyles,
  changeApplicationAward,
  decideApplication,
  reconsiderApplication,
  recommendOnApplication,
  scholarshipReviewContext,
  type AwardState,
  type ScholarshipApplicationRow,
} from '@/lib/scholarships'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { RadioGroup } from '@/components/ui/Toggles'
import { Select } from '@/components/ui/Select'
import { useAddTeamMember } from '@/components/team/useAddTeamMember'

const verdicts: readonly Verdict[] = ['Award', 'Decline']
const outcomes: readonly Outcome[] = ['Approved', 'Declined']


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
  const busyRef = useRef(false)
  const user = useSignedInUser()
  const canManage = can(user, 'scholarship.manage')
  const manageRefusal = refusal(user, 'scholarship.manage')
  const canDecide = can(user, 'scholarship.decide')
  const decideRefusal = refusal(user, 'scholarship.decide')
  const canReconsider = can(user, 'scholarship.reconsider')
  const reconsiderRefusal = refusal(user, 'scholarship.reconsider')
  const [reviewer, setReviewer] = useState(user.name)
  const [verdict, setVerdict] = useState<Verdict>('Award')
  const [outcome, setOutcome] = useState<Outcome>('Approved')
  const [awardTo, setAwardTo] = useState<AwardState>('Active')
  const [note, setNote] = useState('')
  const [reason, setReason] = useState('')
  const members = useTeamMembers()
  const c = useApplicationCase(row.id)
  const people = c
    ? [...new Set([user.name, ...members.filter((m) => !m.archivedAt).map((m) => m.name)])].filter((n) => !c.reviewers.includes(n))
    : []
  const chosenReviewer = people.includes(reviewer) ? reviewer : people[0]
  // A reviewer missing from the team is added from the select's inline section.
  // Called before the early return below, since hooks must run on every render.
  const addReviewer = useAddTeamMember({ current: chosenReviewer ?? '', choose: setReviewer, by: 'name' })
  if (!c) return null

  const done = new Set(currentRecommendations(c).map((r) => r.reviewer))
  const closed = ['Approved', 'Declined', 'Withdrawn'].includes(c.state)
  const reviewContext = scholarshipReviewContext(c)
  const canRecommend =
    (c.state === 'Submitted' || c.state === 'Under Review') &&
    c.reviewers.includes(user.name) &&
    !done.has(user.name) &&
    can(user, 'scholarship.recommend', reviewContext)
  const mayDecide = canDecide && can(user, 'scholarship.decide', reviewContext)
  const decideBlocked = canDecide ? refusal(user, 'scholarship.decide', reviewContext) : decideRefusal
  const award = awardState(c)
  const liveAward = award === 'Pending Activation' || award === 'Active' || award === 'On Hold'
  const nextAwards = awardStates.filter((s) => s !== award)
  const awardChoice = nextAwards.includes(awardTo) ? awardTo : nextAwards[0]

  const safeClose = () => {
    if (!busyRef.current) onClose()
  }

  const run = async (action: (version: number) => Promise<ScholarshipApplicationRow>) => {
    if (busyRef.current) return
    busyRef.current = true
    setBusy(true)
    setError(null)
    try {
      setRow(await action(row.version))
      setNote('')
      setReason('')
      void queryClient.invalidateQueries({ queryKey: ['scholarship-applications'] })
      void queryClient.invalidateQueries({ queryKey: ['scholarship-summary'] })
      void queryClient.invalidateQueries({ queryKey: ['my-scholarships'] })
      void queryClient.invalidateQueries({ queryKey: ['my-award-history'] })
      void queryClient.invalidateQueries({ queryKey: ['messages'] })
      void queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] })
    } catch (err) {
      if (err instanceof ConflictError) {
        void queryClient.invalidateQueries({ queryKey: ['scholarship-applications'] })
        void queryClient.invalidateQueries({ queryKey: ['scholarship-summary'] })
        setError('Someone else changed this application. Close the panel and open it again.')
      } else {
        setError(err instanceof UserFacingError ? err.message : 'This change could not be saved. Try again.')
      }
    } finally {
      busyRef.current = false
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
      onClose={safeClose}
      title={`${row.graduate}, ${row.cycle}`}
      subtitle={`${row.id} · revision ${currentRevision(c)}`}
      footer={<Button type="button" disabled={busy} onClick={safeClose}>Close</Button>}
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
          {canManage && !closed && people.length > 0 && (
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
                <Button type="button" disabled={busy || !chosenReviewer} onClick={() => { if (chosenReviewer) void run((v) => assignApplicationReviewer(row.id, v, chosenReviewer)) }}>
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
            <Button type="button" variant="primary" disabled={busy} onClick={() => void run((v) => recommendOnApplication(row.id, v, verdict, note.trim()))}>
              Record recommendation
            </Button>
          </Section>
        )}
        {c.state === 'Decision Ready' && (
          <Section title="Decision">
            {mayDecide ? (
              <>
                <RadioGroup name="outcome" legend="Outcome" hideLegend options={outcomes} value={outcome} onChange={setOutcome} />
                {noteField('Reason')}
                <Button type="button" variant="primary" disabled={busy} onClick={() => void run((v) => decideApplication(row.id, v, outcome, note.trim()))}>
                  Record decision
                </Button>
              </>
            ) : (
              <p className="text-xs text-ink-soft">{decideBlocked}</p>
            )}
          </Section>
        )}
        {c.state === 'Approved' && liveAward && (
          <Section title="Award">
            {canManage ? (
              <>
                <Select aria-label="Award state" value={awardChoice} onChange={(v) => setAwardTo(v as AwardState)}>
                  {nextAwards.map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </Select>
                {noteField('Reason for the award change')}
                <Button type="button" disabled={busy} onClick={() => void run((v) => changeApplicationAward(row.id, v, awardChoice, note.trim()))}>
                  Change award
                </Button>
              </>
            ) : (
              <p className="text-xs text-ink-soft">{manageRefusal}</p>
            )}
          </Section>
        )}
        {(c.state === 'Approved' || c.state === 'Declined') && (
          <Section title="Reconsideration">
            {canReconsider ? (
              <>
                <p className="text-xs text-ink-soft">Reopens review on a new revision. A live award is held until the new decision.</p>
                <label className="block space-y-1">
                  <span className="text-xs text-ink-soft">Reason for reconsideration</span>
                  <TextArea rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
                </label>
                <Button type="button" disabled={busy} onClick={() => void run((v) => reconsiderApplication(row.id, v, reason.trim()))}>
                  Reconsider
                </Button>
              </>
            ) : (
              <p className="text-xs text-ink-soft">{reconsiderRefusal}</p>
            )}
          </Section>
        )}
      </div>
    </SidePanel>
  )
}
