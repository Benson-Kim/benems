import { SidePanel } from '@/components/ui/SidePanel'
import type { TeacherComment } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { useKept } from '@/components/ui/usePresence'

interface Props {
  comment: TeacherComment | null
  onClose: () => void
}

export function ViewCommentPanel({ comment: current, onClose }: Readonly<Props>) {
  // Kept while the dialog animates closed after the parent clears it
  const comment = useKept(current)
  if (!comment) return null

  return (
    <SidePanel
      open={!!current}
      onClose={onClose}
      title="Comment Details"
      footer={<Button variant="secondary" onClick={onClose}>Close</Button>}
    >
      <div className="space-y-5">
        <div className="flex items-center gap-3">
          <span className={`flex size-10 shrink-0 items-center justify-center rounded-full text-sm font-bold ${comment.avatarColor}`}>
            {comment.initials}
          </span>
          <div>
            <p className="text-sm font-semibold text-ink">{comment.teacherName}</p>
            <p className="text-xs text-ink-soft">{comment.role}</p>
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

        <dl className="space-y-2.5 rounded-lg border border-line p-4 text-xs">
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Date</dt>
            <dd className="font-medium tabular-nums text-ink">{comment.date}</dd>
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
