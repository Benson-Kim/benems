import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import type { Call, Recording } from '../api/types'
import { useRecordingSteps } from '../hooks/useCalls'

function standing({ status, officers_agreed, officers_needed, waiting_for }: Recording): string {
  if (status === 'running') return 'This meeting is being recorded.'
  if (status === 'starting') return 'The recording is starting.'
  if (status === 'stopped') return 'The recording has stopped.'
  if (officers_agreed < officers_needed) return `Not recorded yet. ${officers_agreed} of ${officers_needed} officers have agreed.`
  return waiting_for === 1 ? 'Not recorded yet. 1 person has not agreed.' : `Not recorded yet. ${waiting_for} people have not agreed.`
}

/** For a board meeting only: how its recording stands, and what this person can do about it. */
export function RecordingPanel({ call }: Readonly<{ call: Call }>) {
  const user = useSignedInUser()
  const { form, agreeAsOfficer, withdraw } = useRecordingSteps(call)
  const [isAsking, setIsAsking] = useState(false)
  const { recording } = call
  if (!recording) return null
  const needsOfficers = recording.status === 'off' && recording.officers_agreed < recording.officers_needed
  return (
    <section aria-label="Recording" className="space-y-3 rounded-xl border border-warning/40 bg-warning/10 p-4 text-sm text-ink">
      <p role="status" className="flex items-center gap-2 font-medium">
        {recording.status === 'running' && <span className="size-2.5 rounded-full bg-danger" aria-hidden="true" />}
        {standing(recording)}
      </p>
      <p>It is not end-to-end encrypted. KenyaHELP’s call server can hear and see it.</p>
      {!isAsking && <ErrorNote message={form.error} />}
      <div className="flex flex-wrap gap-2">
        {needsOfficers && can(user, 'call.record') && (
          <Button size="sm" variant="primary" disabled={form.busy} onClick={agreeAsOfficer}>
            Agree as an officer
          </Button>
        )}
        {recording.own_answer === 'GRANTED' && recording.status !== 'stopped' && (
          <Button size="sm" variant="danger-ghost" disabled={form.busy} onClick={() => setIsAsking(true)}>
            Take back my agreement
          </Button>
        )}
      </div>
      <ConfirmActionDialog
        asking={
          isAsking
            ? {
                title: 'Take back your agreement?',
                consequence: 'The recording stops for everyone, and what was recorded so far is deleted unless the law says it must be kept.',
                confirm: 'Stop the recording',
                permanent: true,
              }
            : null
        }
        form={form}
        onConfirm={() => withdraw(() => setIsAsking(false))}
        onClose={() => {
          form.clear()
          setIsAsking(false)
        }}
      />
      {form.modal}
    </section>
  )
}
