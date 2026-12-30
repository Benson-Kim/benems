import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate, formatDateTime } from '@/lib/dates'
import { useSignedInUser } from '@/lib/session'
import type { ApplicationDetail, AssignmentList, AwardDetail, DecisionItem } from '../api/types'
import { useApplicationDetail } from '../hooks/useApplicationDetail'
import { useApplicationMutations } from '../hooks/useApplicationMutations'
import { useAsking } from '../hooks/useAsking'
import { applicationStates, outcomes, recommendations, revisionKinds } from '../model/enums'
import { failureOf, isNoLongerOpen, NOT_OPEN_MESSAGE } from '../model/errors'
import { MAX_REASON, reasonProblem } from '../model/validation'
import { noReviewsMessage, openQuestionNotice, stepAwayConfirmation } from '../model/viewModels'
import { AwardLifecycleSection } from './AwardLifecycleSection'
import { CaseStepsSection } from './CaseStepsSection'
import { ChecklistSection } from './ChecklistSection'
import { DecisionFormSection } from './DecisionFormSection'
import { ConfirmDialog, ErrorNote, LoadFailure, RefusalNote, Section, TextField } from './parts'
import { PolicyGateBanner } from './PolicyGateBanner'
import { RecommendationFormSection } from './RecommendationFormSection'
import { ReconsiderationFormSection } from './ReconsiderationFormSection'
import { ReviewerAssignmentsSection } from './ReviewerAssignmentsSection'
import { WritingPanel } from './WritingPanel'

function RecommendationsSection({ detail }: Readonly<{ detail: ApplicationDetail }>) {
  return (
    <Section title={`Recommendations (${detail.min_required_reviews} needed)`}>
      {detail.reviews.length === 0 && <p className="text-sm text-ink-soft">{noReviewsMessage(detail)}</p>}
      <ul className="space-y-3">
        {detail.reviews.map((review) => (
          <li key={review.id} className="space-y-1 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-ink">{review.reviewer_name}</span>
              <StatusPill label={recommendations[review.recommendation].label} tone={recommendations[review.recommendation].tone} />
            </div>
            <p className="break-words whitespace-pre-wrap text-ink">{review.rationale}</p>
            <p className="text-xs text-ink-soft">
              Revision {review.revision_number}, {formatDateTime(review.submitted_at)}
              {!review.is_current && ' · no longer counts towards a decision'}
            </p>
            {review.may_follow_a_score && (
              <p className="text-xs text-ink-soft">Made after an earlier recommendation, when this reviewer could already read a score.</p>
            )}
          </li>
        ))}
      </ul>
    </Section>
  )
}

const decidedWhen = (decision: DecisionItem) => {
  if (decision.date_precision === 'EXACT_TIMESTAMP' && decision.decided_at) return formatDateTime(decision.decided_at)
  return decision.decided_on ? formatDate(decision.decided_on) : 'date not recorded'
}

function DecisionsSection({ decisions }: Readonly<{ decisions: readonly DecisionItem[] }>) {
  if (decisions.length === 0) return null
  return (
    <Section title="Decisions, newest first">
      <ol className="space-y-3">
        {decisions.map((decision) => (
          <li key={decision.id} className="space-y-1 text-sm">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-ink">{decision.decided_by_name || 'Name not recorded'}</span>
              <StatusPill label={applicationStates[decision.outcome].label} tone={outcomes[decision.outcome].tone} />
            </div>
            <p className="break-words whitespace-pre-wrap text-ink">{decision.reason}</p>
            <p className="text-xs text-ink-soft">
              Revision {decision.revision_number}, {decidedWhen(decision)}
              {decision.source === 'HISTORICAL_IMPORT' && ' · from earlier records'}
            </p>
          </li>
        ))}
      </ol>
    </Section>
  )
}

function RevisionsSection({ detail }: Readonly<{ detail: ApplicationDetail }>) {
  return (
    <Section title="Case history, newest first">
      {detail.received_on && <p className="text-sm text-ink">The application was received on {formatDate(detail.received_on)}.</p>}
      <ol className="space-y-3">
        {detail.revisions.map((revision) => (
          <li key={revision.revision_number} className="space-y-0.5 text-sm">
            <p className="text-ink">
              {revision.revision_number}. {revisionKinds[revision.kind]}
            </p>
            <p className="break-words whitespace-pre-wrap text-ink">{revision.summary}</p>
            <p className="text-xs text-ink-soft">
              {revision.created_by_name}, {formatDateTime(revision.created_at)}
              {revision.is_material && revision.revision_number > 1 && ' · earlier recommendations stopped counting'}
            </p>
          </li>
        ))}
      </ol>
    </Section>
  )
}

function StepAwaySection({ detail, onLeft }: Readonly<{ detail: ApplicationDetail; onLeft: () => void }>) {
  const form = useApplicationMutations(detail, 'step away from this application')
  const [isOpen, setIsOpen] = useState(false)
  const { isAsking, ask, stopAsking } = useAsking(detail.version)
  const [reason, setReason] = useState('')
  if (!isOpen) {
    return (
      <Section title="Conflict of interest">
        <p className="text-sm text-ink-soft">If you know this graduate or stand to gain from this decision, step away from the application.</p>
        <Button size="sm" onClick={() => setIsOpen(true)}>
          Declare a conflict and step away
        </Button>
      </Section>
    )
  }
  return (
    <Section title="Conflict of interest">
      <form
        noValidate
        aria-label="Declare a conflict"
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          const problem = reasonProblem(reason)
          if (problem) {
            form.refuse(problem)
            return
          }
          form.clear()
          ask()
        }}
      >
        {!isAsking && <ErrorNote message={form.error} />}
        <TextField label="What is your conflict of interest?" value={reason} onChange={setReason} maxLength={MAX_REASON} disabled={form.busy} />
        <div className="flex justify-end gap-2">
          <Button size="sm" disabled={form.busy} onClick={() => setIsOpen(false)}>
            Cancel
          </Button>
          <Button size="sm" type="submit" variant="danger" disabled={form.busy}>
            Step away
          </Button>
        </div>
      </form>
      <ConfirmDialog
        asking={isAsking ? stepAwayConfirmation : null}
        form={form}
        onClose={stopAsking}
        onConfirm={() => form.stepAway(reason.trim(), onLeft)}
      />
      {form.modal}
    </Section>
  )
}

interface CaseProps {
  detail: ApplicationDetail
  userId: string
  eligible: AssignmentList['eligible_reviewers'] | undefined
  decisions: readonly DecisionItem[]
  award: AwardDetail | undefined
  onLeft: () => void
}

/** The whole case, in the order a reviewer or approver reads it. Each part shows only what this person may see or do. */
export function ApplicationCase({ detail, userId, eligible, decisions, award, onLeft }: Readonly<CaseProps>) {
  const question = openQuestionNotice(detail)
  return (
    <div className="space-y-4">
      <PolicyGateBanner decisionsEnabled={detail.decisions_enabled} />
      {question && <RefusalNote>{question}</RefusalNote>}
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <StatusPill label={applicationStates[detail.state].label} tone={applicationStates[detail.state].tone} />
        <span className="break-words text-ink">{detail.course_label}</span>
      </div>
      <p className="text-xs text-ink-soft">
        {detail.received_on ? `Received ${formatDate(detail.received_on)}` : 'Not submitted yet'}
        {detail.enrollment_label && ` · ${detail.enrollment_label}`}
      </p>
      {detail.withdrawal_reason && <p className="text-sm break-words text-ink">Withdrawn: {detail.withdrawal_reason}</p>}
      <CaseStepsSection detail={detail} />
      <ChecklistSection detail={detail} />
      <ReviewerAssignmentsSection detail={detail} userId={userId} eligible={eligible} />
      <RecommendationsSection detail={detail} />
      <RecommendationFormSection detail={detail} userId={userId} />
      <DecisionFormSection detail={detail} />
      <DecisionsSection decisions={decisions} />
      <AwardLifecycleSection detail={detail} award={award} />
      <ReconsiderationFormSection detail={detail} />
      <RevisionsSection detail={detail} />
      <StepAwaySection detail={detail} onLeft={onLeft} />
    </div>
  )
}

export function LoadedCase({ id, onLeft }: Readonly<{ id: string; onLeft: () => void }>) {
  const { accountId, memberId } = useSignedInUser()
  const { detail, assignments, decisions, award } = useApplicationDetail(id)
  if (isNoLongerOpen(detail.error)) return <p role="alert" className="text-sm text-danger">{NOT_OPEN_MESSAGE}</p>
  if (detail.isError && !detail.data) {
    const { message } = failureOf(detail.error, 'This application could not be loaded.')
    return <LoadFailure message={message} retry={detail.refetch} busy={detail.isFetching} />
  }
  if (!detail.data) return <p className="text-sm text-ink-soft">Loading the application…</p>
  const missing = [assignments, decisions, award].filter((part) => part.isError)
  return (
    <div className="space-y-4">
      {detail.isError && (
        <LoadFailure message="The latest details could not be loaded, so what you see may be out of date." retry={detail.refetch} busy={detail.isFetching} />
      )}
      {missing.length > 0 && (
        <LoadFailure
          message="Part of this application could not be loaded, so what you see is incomplete."
          retry={() => missing.map((part) => part.refetch())}
          busy={missing.some((part) => part.isFetching)}
        />
      )}
      <ApplicationCase
        detail={detail.data}
        userId={accountId || memberId}
        eligible={assignments.data?.eligible_reviewers}
        decisions={decisions.data ?? []}
        award={award.data}
        onLeft={onLeft}
      />
    </div>
  )
}

interface DrawerProps {
  id: string
  title: string
  subtitle: string
  onClose: () => void
  /** The person stepped away, so the case is no longer open to them. */
  onLeft: () => void
}

export function ApplicationReviewDrawer({ id, title, subtitle, onClose, onLeft }: Readonly<DrawerProps>) {
  return (
    <WritingPanel onClose={onClose} title={title} subtitle={subtitle} width="max-w-2xl">
      <LoadedCase id={id} onLeft={onLeft} />
    </WritingPanel>
  )
}
