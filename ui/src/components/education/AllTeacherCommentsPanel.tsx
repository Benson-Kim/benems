import { useState } from 'react'
import { Pencil, Trash2 } from 'lucide-react'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import { Tabs } from '@/components/ui/Tabs'
import type { TeacherComment } from '@/lib/educationTypes'

interface Props {
  open: boolean
  comments: TeacherComment[]
  onClose: () => void
  onAddComment: () => void
  onEdit: (c: TeacherComment) => void
  onDelete: (c: TeacherComment) => void
}

export function AllTeacherCommentsPanel({ open, comments, onClose, onAddComment, onEdit, onDelete }: Props) {
  const [subTab, setSubTab] = useState('all')

  const teachers = Array.from(new Set(comments.map((c) => c.teacherName)))
  const [byTeacher, setByTeacher] = useState(teachers[0] ?? '')

  const visible = subTab === 'all' ? comments : comments.filter((c) => c.teacherName === byTeacher)

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      title="Teacher Comments"
      subtitle="Feedback and comments provided by teachers for this record."
    >
      <div className="-mx-6 -mt-2 mb-5 px-6">
        <Tabs
          items={[
            { value: 'all', label: 'All Comments', count: comments.length },
            { value: 'by-teacher', label: 'By Teacher' },
          ]}
          value={subTab}
          onChange={setSubTab}
        />
      </div>

      <div className="space-y-4">
        <ModalButton
          variant="primary"
          className="w-full"
          onClick={onAddComment}
        >
          Add Teacher Comment
        </ModalButton>

        {subTab === 'by-teacher' && (
          <select
            value={byTeacher}
            onChange={(e) => setByTeacher(e.target.value)}
            className="w-full rounded-lg border border-line bg-surface px-3.5 py-2.5 text-sm text-ink focus:border-action focus:outline-none"
          >
            {teachers.map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
        )}

        <div className="space-y-4">
          {visible.map((c) => (
            <div key={c.id} className="rounded-xl border border-line p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-3">
                  <span className={`flex size-9 shrink-0 items-center justify-center rounded-full text-sm font-bold ${c.avatarColor}`}>
                    {c.initials}
                  </span>
                  <div>
                    <p className="font-semibold text-ink">{c.teacherName}</p>
                    <p className="text-xs text-ink-soft">{c.role}</p>
                  </div>
                </div>
                {c.isLatest && (
                  <span className="shrink-0 rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">
                    Latest
                  </span>
                )}
              </div>
              <p className="mt-2.5 text-sm text-ink-soft">{c.comment}</p>
              <div className="mt-3 flex items-center justify-between">
                <p className="text-xs text-ink-soft">{c.date} &middot; {c.time}</p>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => onEdit(c)}
                    aria-label="Edit comment"
                    className="rounded-md p-1.5 text-ink-soft hover:bg-surface-muted"
                  >
                    <Pencil className="size-4" />
                  </button>
                  <button
                    onClick={() => onDelete(c)}
                    aria-label="Delete comment"
                    className="rounded-md p-1.5 text-brand-red hover:bg-brand-red/5"
                  >
                    <Trash2 className="size-4" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>

        <p className="text-sm text-ink-soft">
          Showing <span className="font-medium text-ink">1</span> to{' '}
          <span className="font-medium text-ink">{visible.length}</span> of{' '}
          <span className="font-medium text-ink">{visible.length}</span> comments
        </p>
      </div>
    </SidePanel>
  )
}
