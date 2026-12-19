import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import type { TeacherComment } from '@/lib/educationTypes'

interface Props {
  comment: TeacherComment | null
  onClose: () => void
}

export function ViewCommentPanel({ comment, onClose }: Props) {
  if (!comment) return null

  return (
    <SidePanel
      open={!!comment}
      onClose={onClose}
      title="Comment Details"
      footer={<ModalButton variant="secondary" onClick={onClose}>Close</ModalButton>}
    >
      <div className="space-y-5">
        <div className="flex items-center gap-3">
          <span className={`flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-bold ${comment.avatarColor}`}>
            {comment.initials}
          </span>
          <div>
            <p className="font-semibold text-ink">{comment.teacherName}</p>
            <p className="text-sm text-ink-soft">{comment.role}</p>
          </div>
          {comment.isLatest && (
            <span className="ml-auto rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">
              Latest
            </span>
          )}
        </div>

        <div className="space-y-1.5">
          <p className="text-sm font-medium text-ink-soft">Comment</p>
          <p className="text-sm text-ink">{comment.comment}</p>
        </div>

        <dl className="space-y-3 rounded-lg border border-line p-4 text-sm">
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Date</dt>
            <dd className="font-medium text-ink">{comment.date}</dd>
          </div>
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Time</dt>
            <dd className="font-medium text-ink">{comment.time}</dd>
          </div>
        </dl>
      </div>
    </SidePanel>
  )
}
