import { AlertTriangle, Trash2 } from 'lucide-react'
import { Modal, ModalButton } from '@/components/ui/Modal'
import { MemberSummaryCard } from './MemberSummaryCard'
import type { FamilyMember } from '@/lib/familyTypes'

interface Props {
  member: FamilyMember | null
  beneficiaryName: string
  onClose: () => void
  onDelete: () => void
}

export function DeleteMemberModal({ member, beneficiaryName, onClose, onDelete }: Props) {
  if (!member) return null

  return (
    <Modal
      open={!!member}
      onClose={onClose}
      title="Delete Family Member"
      size="sm"
      footer={
        <>
          <ModalButton variant="secondary" onClick={onClose}>Cancel</ModalButton>
          <ModalButton variant="danger" onClick={onDelete}>
            <span className="flex items-center gap-2">
              <Trash2 className="size-4" /> Delete Member
            </span>
          </ModalButton>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex items-start gap-2.5 rounded-lg border border-brand-red/20 bg-brand-red/5 px-4 py-3">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-brand-red" />
          <div className="text-sm">
            <p className="font-medium text-ink">Are you sure you want to delete this family member?</p>
            <p className="mt-0.5 text-ink-soft">This action cannot be undone and will permanently remove their records.</p>
          </div>
        </div>

        <MemberSummaryCard member={member} />

        <p className="text-sm text-ink-soft">
          This member will be removed from <span className="font-medium text-ink">{beneficiaryName}</span>'s family record.
        </p>
      </div>
    </Modal>
  )
}
