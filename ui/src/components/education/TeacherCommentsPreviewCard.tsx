import { MessageSquare } from 'lucide-react'
import type { TeacherComment } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'

interface Props {
  comments: TeacherComment[]
  onViewAll: () => void
}

export function TeacherCommentsPreviewCard({ comments, onViewAll }: Readonly<Props>) {
  const latest = comments.find((c) => c.isLatest) ?? comments[0]

  return (
    <div className="rounded-xl border border-line bg-surface p-5">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2.5">
          <span className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
            <MessageSquare className="size-4" />
          </span>
          <h2 className="text-base font-semibold text-ink">Teacher Comments</h2>
        </div>
        <Button onClick={onViewAll} variant="link">
          View all
        </Button>
      </div>

      {latest ? (
        <div className="rounded-lg bg-amber-50 p-3.5">
          <p className="text-sm text-ink-soft">{latest.comment}</p>
          <p className="mt-2 text-sm font-medium text-ink">&mdash; {latest.teacherName} ({latest.role})</p>
          <p className="text-xs text-ink-soft">{latest.date}</p>
        </div>
      ) : (
        <p className="text-sm text-ink-soft">No teacher comments yet.</p>
      )}
    </div>
  )
}
