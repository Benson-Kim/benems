import { useState } from 'react'
import { UserX, AlertTriangle } from 'lucide-react'
import { Modal, ModalButton } from '@/components/ui/Modal'
import { MemberSummaryCard } from './MemberSummaryCard'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { FamilyMember } from '@/lib/familyTypes'

const reasons = ['Moved away', 'Deceased', 'No longer involved in family', 'Relationship ended', 'Other']
const NOTES_LIMIT = 300

interface Props {
  member: FamilyMember | null
  onClose: () => void
  onDeactivate: (reason: string, notes: string) => void
}

export function DeactivateMemberModal({ member, onClose, onDeactivate }: Props) {
  const [reason, setReason] = useState('')
  const [notes, setNotes] = useState('')

  if (!member) return null

  // Clear the form whenever the modal is dismissed, by way of either path,
  // so it always opens fresh for the next member (no effect needed).
  const reset = () => {
    setReason('')
    setNotes('')
  }

  const handleClose = () => {
    reset()
    onClose()
  }

  return (
    <Modal
      open={!!member}
      onClose={handleClose}
      title="Deactivate Family Member"
      icon={<UserX className="size-5 text-brand-red" />}
      footer={
        <>
          <ModalButton variant="secondary" onClick={handleClose}>Cancel</ModalButton>
          <ModalButton
            variant="danger"
            disabled={!reason}
            onClick={() => {
              onDeactivate(reason, notes)
              reset()
            }}
          >
            Deactivate Member
          </ModalButton>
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
          <label className={labelClass}>
            Reason for Deactivation <span className="text-brand-red">*</span>
          </label>
          <select value={reason} onChange={(e) => setReason(e.target.value)} className={inputClass}>
            <option value="" disabled>Select reason</option>
            {reasons.map((r) => (
              <option key={r} value={r}>{r}</option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>Additional Notes (Optional)</label>
          <div className="relative">
            <textarea
              value={notes}
              maxLength={NOTES_LIMIT}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Add any additional notes..."
              rows={3}
              className={`${inputClass} resize-none pb-6`}
            />
            <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
              {notes.length}/{NOTES_LIMIT}
            </span>
          </div>
        </div>
      </div>
    </Modal>
  )
}
