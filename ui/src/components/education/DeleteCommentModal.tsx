import { AlertTriangle, Trash2 } from 'lucide-react'
import { Modal, ModalButton } from '@/components/ui/Modal'
import type { TeacherComment } from '@/lib/educationTypes'

interface Props {
  comment: TeacherComment | null
  onClose: () => void
  onDelete: () => void
}

export function DeleteCommentModal({ comment, onClose, onDelete }: Props) {
  if (!comment) return null

  return (
    <Modal
      open={!!comment}
      onClose={onClose}
      title="Delete Teacher Comment"
      size="sm"
      footer={
        <>
          <ModalButton variant="secondary" onClick={onClose}>Cancel</ModalButton>
          <ModalButton variant="danger" onClick={onDelete}>
            <span className="flex items-center gap-2">
              <Trash2 className="size-4" /> Delete Comment
            </span>
          </ModalButton>
        </>
      }
    >
      <div className="space-y-4">
        <div className="flex items-start gap-2.5 rounded-lg border border-brand-red/20 bg-brand-red/5 px-4 py-3">
          <AlertTriangle className="mt-0.5 size-4 shrink-0 text-brand-red" />
          <div className="text-sm">
            <p className="font-medium text-ink">Are you sure you want to delete this comment?</p>
            <p className="mt-0.5 text-ink-soft">This action cannot be undone.</p>
          </div>
        </div>

        <div className="rounded-lg border border-line p-4">
          <div className="flex items-center gap-2.5">
            <span className={`flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-bold ${comment.avatarColor}`}>
              {comment.initials}
            </span>
            <div>
              <p className="text-sm font-semibold text-ink">{comment.teacherName}</p>
              <p className="text-xs text-ink-soft">{comment.role}</p>
            </div>
          </div>
          <p className="mt-2.5 line-clamp-2 text-sm text-ink-soft">{comment.comment}</p>
        </div>
      </div>
    </Modal>
  )
}
