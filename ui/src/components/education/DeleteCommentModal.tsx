import { AlertTriangle, Trash2 } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import type { TeacherComment } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'

interface Props {
  comment: TeacherComment | null
  onClose: () => void
  onDelete: () => void
}

export function DeleteCommentModal({ comment: current, onClose, onDelete }: Readonly<Props>) {
  // Kept while the dialog animates closed after the parent clears it
  const comment = useKept(current)
  if (!comment) return null

  return (
    <Modal
      open={!!current}
      onClose={onClose}
      title="Delete Teacher Comment"
      size="sm"
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button type="button" variant="danger" disabled={!current} onClick={() => { if (current) onDelete() }}>
            <span className="flex items-center gap-2">
              <Trash2 className="size-4" /> Delete Comment
            </span>
          </Button>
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
