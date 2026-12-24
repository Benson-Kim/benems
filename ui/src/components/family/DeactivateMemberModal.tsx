import { useId, useState } from 'react'
import { UserX, AlertTriangle } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { MemberSummaryCard } from './MemberSummaryCard'
import { labelClass } from '@/lib/formStyles'
import type { FamilyMember } from '@/lib/familyTypes'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'
import { TextArea } from '@/components/ui/TextArea'
import { Select } from '@/components/ui/Select'

const reasons = ['Moved away', 'Deceased', 'No longer involved in family', 'Relationship ended', 'Other']
const NOTES_LIMIT = 300

interface Props {
  member: FamilyMember | null
  busy?: boolean
  error?: string | null
  onClose: () => void
  onDeactivate: (reason: string, notes: string) => void
}

export function DeactivateMemberModal({ member: current, busy = false, error, onClose, onDeactivate }: Readonly<Props>) {
  // Kept while the dialog animates closed after the parent clears it
  const member = useKept(current)
  const fieldId = useId()
  const [reason, setReason] = useState('')
  const [notes, setNotes] = useState('')

  const [prevMemberId, setPrevMemberId] = useState(current?.id)
  if (current?.id !== prevMemberId) {
    setPrevMemberId(current?.id)
    if (current) {
      setReason('')
      setNotes('')
    }
  }

  if (!member) return null

  return (
    <Modal
      open={!!current}
      onClose={onClose}
      title="Deactivate Family Member"
      icon={<UserX className="size-5 text-brand-red" />}
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            variant="danger"
            disabled={!current || !reason || busy}
            onClick={() => {
              if (!current || !reason || busy) return
              onDeactivate(reason, notes.trim())
            }}
          >
            Deactivate Member
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <div className="flex items-start gap-2.5 rounded-lg border border-warning/20 bg-warning/10 px-4 py-3">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" />
          <p className="text-sm text-ink">
            Deactivating a family member will hide them from primary contact lists and active member views. Their
            historical information will be retained in the system.
          </p>
        </div>

        <div className="space-y-1.5">
          <p className={labelClass}>Selected Member</p>
          <MemberSummaryCard member={member} />
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-reason`} className={labelClass}>
            Reason for Deactivation <span className="text-brand-red">*</span>
          </label>
          <Select id={`${fieldId}-reason`} value={reason} onChange={(v) => setReason(v)}>
            <option value="" disabled>Select reason</option>
            {reasons.map((r) => (
              <option key={r} value={r}>{r}</option>
            ))}
          </Select>
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-notes`} className={labelClass}>Additional Notes (Optional)</label>
          <TextArea
              id={`${fieldId}-notes`}
              value={notes}
              maxLength={NOTES_LIMIT}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add any additional notes..."
              rows={3}
            />
        </div>
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      </div>
    </Modal>
  )
}
