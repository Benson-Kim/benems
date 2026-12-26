import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { RadioGroup } from '@/components/ui/Toggles'
import type { ApprovalStatus, Mission, PlanDecision } from '../api/types'
import { useMissionMutations } from '../hooks/useMissionMutations'
import { gateLabels, label, type ApprovalOutcome, type Gate } from '../model/enums'
import { confirmDecision, datesOf } from '../model/viewModels'
import { FormDrawer } from './FormDrawer'

const OUTCOME_LABELS: Record<ApprovalOutcome, string> = { APPROVED: 'Approve this plan', REJECTED: 'Reject this plan', WITHDRAWN: 'Withdraw the approval' }
const WITH_APPROVAL: readonly ApprovalOutcome[] = ['REJECTED', 'WITHDRAWN']
const WITHOUT_APPROVAL: readonly ApprovalOutcome[] = ['APPROVED', 'REJECTED']
const ONLY_APPROVALS: ReadonlySet<Gate> = new Set(['OPERATIONS_APPROVAL', 'SCHOOL_PERMISSION_APPROVAL', 'SAFEGUARDING_APPROVAL'])

interface Props {
  trip: Mission
  status: ApprovalStatus
  onClose: () => void
  onDecided: (decision: PlanDecision) => void
}

export function PlanApprovalDrawer({ trip: latest, status, onClose, onDecided }: Readonly<Props>) {
  const { form, decide } = useMissionMutations()
  // The plan the person is reading. A decision names this version, so it never lands on a plan that changed behind it.
  const [trip, setTrip] = useState(latest)
  const [outcome, setOutcome] = useState<ApprovalOutcome | undefined>(undefined)
  const [isAsking, setIsAsking] = useState(false)
  const isOutdated = latest.version !== trip.version
  const isApproved = status.current?.outcome === 'APPROVED'
  const missing = (trip.plan?.unmet ?? []).filter((gate) => !ONLY_APPROVALS.has(gate))

  const submit = () => {
    if (isOutdated) {
      form.clear()
      setTrip(latest)
      setOutcome(undefined)
      return
    }
    if (!outcome) return form.refuse('Choose a decision.')
    form.clear()
    setIsAsking(true)
  }

  return (
    <>
      <FormDrawer
        title={label(status.category)}
        subtitle={`Revision ${trip.programme_revision} of ${trip.title}`}
        submitLabel={isOutdated ? 'Read the latest plan' : 'Continue'}
        form={form}
        onSubmit={submit}
        onClose={onClose}
      >
        {isOutdated ? (
          <p role="alert" className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
            The plan changed while you had it open, and is now at revision {latest.programme_revision}. Read the latest plan before you decide.
          </p>
        ) : (
          <>
            <p className="text-sm text-ink">
              {[datesOf(trip) ?? 'No dates yet', trip.venue || 'no base yet'].join(', ')}. A decision covers this revision only: its dates, places, sessions, planned
              counts and logistics.
            </p>
            {missing.length > 0 && (
              <div className="space-y-1 text-sm text-ink">
                <p className="font-medium">Still open in this plan:</p>
                <ul className="list-disc space-y-1 pl-5">
                  {missing.map((gate) => (
                    <li key={gate}>{gateLabels[gate]}</li>
                  ))}
                </ul>
              </div>
            )}
            <RadioGroup
              name="decision"
              legend="Your decision"
              options={isApproved ? WITH_APPROVAL : WITHOUT_APPROVAL}
              optionLabel={(option) => OUTCOME_LABELS[option]}
              value={outcome}
              onChange={setOutcome}
            />
            <p className="text-xs text-ink-soft">You are asked for a sign-in code before the decision is recorded.</p>
          </>
        )}
      </FormDrawer>
      <ConfirmActionDialog
        asking={isAsking && outcome ? confirmDecision(trip, status.category, outcome) : null}
        form={form}
        onConfirm={() => outcome && decide(trip, status.category, outcome, onDecided)}
        onClose={() => setIsAsking(false)}
      />
    </>
  )
}
