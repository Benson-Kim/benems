import { useState } from 'react'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { TeacherComment } from '@/lib/educationTypes'

const teachers = [
  { name: 'Mr. David Mwangi', role: 'Class Teacher' },
  { name: 'Mrs. Anne Kimani', role: 'Science Teacher' },
  { name: 'Mr. James Otieno', role: 'English Teacher' },
]
const COMMENT_LIMIT = 1000

interface Props {
  open: boolean
  editing: TeacherComment | null
  onClose: () => void
  onSave: (data: { teacherName: string; role: string; comment: string }) => void
}

export function TeacherCommentPanel({ open, editing, onClose, onSave }: Props) {
  const [teacherName, setTeacherName] = useState(editing?.teacherName ?? teachers[0].name)
  const [comment, setComment] = useState(editing?.comment ?? '')

  // Reset the draft back to its starting values whenever the panel is dismissed,
  // by way of either path, so the next time it opens (for a possibly different
  // comment) it's fresh.
  const reset = () => {
    setTeacherName(editing?.teacherName ?? teachers[0].name)
    setComment(editing?.comment ?? '')
  }

  const handleClose = () => {
    reset()
    onClose()
  }

  const role = teachers.find((t) => t.name === teacherName)?.role ?? editing?.role ?? ''

  return (
    <SidePanel
      open={open}
      onClose={handleClose}
      title={editing ? 'Edit Teacher Comment' : 'Add Teacher Comment'}
      subtitle="Record feedback from a teacher about this student's academic record."
      footer={
        <>
          <ModalButton variant="secondary" onClick={handleClose}>Cancel</ModalButton>
          <ModalButton
            variant="primary"
            disabled={!comment.trim()}
            onClick={() => {
              onSave({ teacherName, role, comment })
              reset()
            }}
          >
            {editing ? 'Save Changes' : 'Add Comment'}
          </ModalButton>
        </>
      }
    >
      <div className="space-y-5">
        <div className="space-y-1.5">
          <label className={labelClass}>
            Teacher <span className="text-brand-red">*</span>
          </label>
          <select value={teacherName} onChange={(e) => setTeacherName(e.target.value)} className={inputClass}>
            {teachers.map((t) => (
              <option key={t.name} value={t.name}>{t.name} &middot; {t.role}</option>
            ))}
          </select>
        </div>

        <div className="space-y-1.5">
          <label className={labelClass}>
            Comment <span className="text-brand-red">*</span>
          </label>
          <div className="relative">
            <textarea
              value={comment}
              maxLength={COMMENT_LIMIT}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Write the teacher's feedback or comment..."
              rows={6}
              className={`${inputClass} resize-none pb-6`}
            />
            <span className="pointer-events-none absolute bottom-2 right-3 text-xs text-ink-soft">
              {comment.length}/{COMMENT_LIMIT}
            </span>
          </div>
        </div>
      </div>
    </SidePanel>
  )
}
