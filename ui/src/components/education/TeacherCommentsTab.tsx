import { useEffect, useState } from 'react'
import { MoreVertical, Eye, Pencil, Copy, Trash2, FileEdit, Check } from 'lucide-react'
import { Menu, type MenuItem } from '@/components/ui/Menu'
import { useContextMenu } from '@/components/ui/useContextMenu'
import type { TeacherComment } from '@/lib/educationTypes'
import { Button, IconButton } from '@/components/ui/Button'

interface Props {
  comments: TeacherComment[]
  onAddComment?: () => void
  onViewDetails: (c: TeacherComment) => void
  onEdit?: (c: TeacherComment) => void
  /** may return a promise (a clipboard write); the confirmation shows once it succeeds */
  onCopy: (c: TeacherComment) => void | Promise<void>
  onDelete?: (c: TeacherComment) => void
}

export function TeacherCommentsTab({ comments, onAddComment, onViewDetails, onEdit, onCopy, onDelete }: Readonly<Props>) {
  const context = useContextMenu()
  // The menu closes on click, so the card itself confirms the copy for a moment
  const [copied, setCopied] = useState<{ id: string; seq: number } | null>(null)
  const [copyFailed, setCopyFailed] = useState<{ id: string; seq: number } | null>(null)
  const copiedId = copied?.id ?? null
  const copyFailedId = copyFailed?.id ?? null
  useEffect(() => {
    if (!copied) return
    const timer = setTimeout(() => setCopied(null), 1800)
    return () => clearTimeout(timer)
  }, [copied])
  useEffect(() => {
    if (!copyFailed) return
    const timer = setTimeout(() => setCopyFailed(null), 2400)
    return () => clearTimeout(timer)
  }, [copyFailed])
  const copy = (c: TeacherComment) =>
    Promise.resolve(onCopy(c)).then(
      () => {
        setCopyFailed(null)
        setCopied((prev) => ({ id: c.id, seq: (prev?.seq ?? 0) + 1 }))
      },
      () => {
        setCopied(null)
        setCopyFailed((prev) => ({ id: c.id, seq: (prev?.seq ?? 0) + 1 }))
      },
    )

  const actionsFor = (c: TeacherComment): MenuItem[] => {
    const items: MenuItem[] = [{ label: 'View Details', icon: Eye, onClick: () => onViewDetails(c) }]
    if (onEdit) items.push({ label: 'Edit Comment', icon: Pencil, onClick: () => onEdit(c) })
    items.push({ label: 'Copy Comment', icon: Copy, onClick: () => void copy(c) })
    if (onDelete) items.push({ label: 'Delete Comment', icon: Trash2, onClick: () => onDelete(c), variant: 'danger', divider: true })
    return items
  }

  return (
    <div className="space-y-4">
      {onAddComment && (
        <Button type="button" onClick={onAddComment} variant="primary">
          <FileEdit className="size-4" /> Add Teacher Comment
        </Button>
      )}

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
                    <p className="text-sm font-semibold text-ink">{c.teacherName}</p>
                    <span className="text-xs text-ink-soft">{c.role}</span>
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
                {copyFailedId === c.id && (
                  <span role="alert" className="animate-content-in inline-flex items-center gap-1 rounded-full bg-danger/10 px-2 py-0.5 text-xs font-medium text-danger">
                    Copy failed
                  </span>
                )}
                <span className="whitespace-nowrap text-xs text-ink-soft">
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
            <p className="mt-2.5 text-xs text-ink-soft">{c.comment}</p>
          </div>
        ))}
      </div>

      <p className="text-sm text-ink-soft">
        Showing <span className="font-medium text-ink">{comments.length === 0 ? 0 : 1}</span> to{' '}
        <span className="font-medium text-ink">{comments.length}</span> of{' '}
        <span className="font-medium text-ink">{comments.length}</span> comments
      </p>
      {context.menu}
    </div>
  )
}
