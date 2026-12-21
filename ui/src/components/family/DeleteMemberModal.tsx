import { AlertTriangle, Trash2 } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { MemberSummaryCard } from './MemberSummaryCard'
import type { FamilyMember } from '@/lib/familyTypes'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'

interface Props {
  member: FamilyMember | null
  beneficiaryName: string
  onClose: () => void
  onDelete: () => void
}

export function DeleteMemberModal({ member: current, beneficiaryName, onClose, onDelete }: Readonly<Props>) {
  // Kept while the dialog animates closed after the parent clears it
  const member = useKept(current)
  if (!member) return null

  return (
    <Modal
      open={!!current}
      onClose={onClose}
      title="Delete Family Member"
      size="sm"
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="danger" disabled={!current} onClick={() => { if (current) onDelete() }}>
            <span className="flex items-center gap-2">
              <Trash2 className="size-4" /> Delete Member
            </span>
          </Button>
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
