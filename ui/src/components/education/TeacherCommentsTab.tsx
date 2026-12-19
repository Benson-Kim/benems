import { MoreVertical, Eye, Pencil, Copy, Trash2, FileEdit } from 'lucide-react'
import { Menu } from '@/components/ui/Menu'
import type { TeacherComment } from '@/lib/educationTypes'

interface Props {
  comments: TeacherComment[]
  onAddComment: () => void
  onViewDetails: (c: TeacherComment) => void
  onEdit: (c: TeacherComment) => void
  onCopy: (c: TeacherComment) => void
  onDelete: (c: TeacherComment) => void
}

export function TeacherCommentsTab({ comments, onAddComment, onViewDetails, onEdit, onCopy, onDelete }: Props) {
  return (
    <div className="space-y-4">
      <button
        onClick={onAddComment}
        className="flex items-center gap-1.5 rounded-lg bg-action px-3.5 py-2 text-sm font-medium text-white hover:bg-action-hover"
      >
        <FileEdit className="size-4" /> Add Teacher Comment
      </button>

      <div className="space-y-3.5">
        {comments.map((c) => (
          <div key={c.id} className="rounded-xl border border-line p-4">
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                <span className={`flex size-9 shrink-0 items-center justify-center rounded-full text-sm font-bold ${c.avatarColor}`}>
                  {c.initials}
                </span>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="font-semibold text-ink">{c.teacherName}</p>
                    <span className="text-sm text-ink-soft">{c.role}</span>
                    {c.isLatest && (
                      <span className="rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">
                        Latest
                      </span>
                    )}
                  </div>
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-3">
                <span className="whitespace-nowrap text-sm text-ink-soft">
                  {c.date} &middot; {c.time}
                </span>
                <Menu
                  trigger={
                    <button className="rounded-md p-1.5 text-ink-soft hover:bg-surface-muted" aria-label="Comment actions">
                      <MoreVertical className="size-4" />
                    </button>
                  }
                  items={[
                    { label: 'View Details', icon: Eye, onClick: () => onViewDetails(c) },
                    { label: 'Edit Comment', icon: Pencil, onClick: () => onEdit(c) },
                    { label: 'Copy Comment', icon: Copy, onClick: () => onCopy(c) },
                    { label: 'Delete Comment', icon: Trash2, onClick: () => onDelete(c), variant: 'danger', divider: true },
                  ]}
                />
              </div>
            </div>
            <p className="mt-2.5 text-sm text-ink-soft">{c.comment}</p>
          </div>
        ))}
      </div>

      <p className="text-sm text-ink-soft">
        Showing <span className="font-medium text-ink">1</span> to{' '}
        <span className="font-medium text-ink">{comments.length}</span> of{' '}
        <span className="font-medium text-ink">{comments.length}</span> comments
      </p>
    </div>
  )
}
