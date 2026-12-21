import { useEffect, useState } from 'react'
import { MoreVertical, Eye, Pencil, Copy, Trash2, FileEdit, Check } from 'lucide-react'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { useContextMenu } from '@/components/ui/useContextMenu'
import type { TeacherComment } from '@/lib/educationTypes'
import { Button, IconButton } from '@/components/ui/Button'

interface Props {
  comments: TeacherComment[]
  onAddComment: () => void
  onViewDetails: (c: TeacherComment) => void
  onEdit: (c: TeacherComment) => void
  /** may return a promise (a clipboard write); the confirmation shows once it succeeds */
  onCopy: (c: TeacherComment) => void | Promise<void>
  onDelete: (c: TeacherComment) => void
}

export function TeacherCommentsTab({ comments, onAddComment, onViewDetails, onEdit, onCopy, onDelete }: Readonly<Props>) {
  const context = useContextMenu()
  // The menu closes on click, so the card itself confirms the copy for a moment
  const [copiedId, setCopiedId] = useState<string | null>(null)
  useEffect(() => {
    if (!copiedId) return
    const timer = setTimeout(() => setCopiedId(null), 1800)
    return () => clearTimeout(timer)
  }, [copiedId])
  const copy = (c: TeacherComment) =>
    Promise.resolve(onCopy(c)).then(
      () => setCopiedId(c.id),
      () => {},
    )

  const actionsFor = (c: TeacherComment): MenuItem[] => [
    { label: 'View Details', icon: Eye, onClick: () => onViewDetails(c) },
    { label: 'Edit Comment', icon: Pencil, onClick: () => onEdit(c) },
    { label: 'Copy Comment', icon: Copy, onClick: () => void copy(c) },
    { label: 'Delete Comment', icon: Trash2, onClick: () => onDelete(c), variant: 'danger', divider: true },
  ]

  return (
    <div className="space-y-4">
      <Button
        onClick={onAddComment} variant="primary"
      >
        <FileEdit className="size-4" /> Add Teacher Comment
      </Button>

      <div className="space-y-3.5">
        {comments.map((c) => (
          <div
            key={c.id}
            onContextMenu={(e) => context.openAt(e, actionsFor(c), c.id)}
            className={`rounded-xl border border-line p-4 transition-shadow ${context.activeKey === c.id ? "ring-2 ring-action/25" : ""}`}
          >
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
                {copiedId === c.id && (
                  <span role="status" className="animate-content-in inline-flex items-center gap-1 rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">
                    <Check className="size-3" /> Copied
                  </span>
                )}
                <span className="whitespace-nowrap text-sm text-ink-soft">
                  {c.date} &middot; {c.time}
                </span>
                <Menu
                  trigger={
                    <IconButton aria-label="Comment actions">
                      <MoreVertical className="size-4" />
                    </IconButton>
                  }
                  items={actionsFor(c)}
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
      {context.menu}
    </div>
  )
}
