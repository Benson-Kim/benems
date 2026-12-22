import { useId, useState } from 'react'
import { SidePanel } from '@/components/ui/SidePanel'
import { inputClass, labelClass } from '@/lib/formStyles'
import type { TeacherComment } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { TextArea } from '@/components/ui/TextArea'
import { Select } from '@/components/ui/Select'
import { AddedNote, CreateSection } from '@/components/ui/CreateSection'
import { useKept } from '@/components/ui/usePresence'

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

export function TeacherCommentPanel({ open, editing, onClose, onSave }: Readonly<Props>) {
  const fieldId = useId()
  const [teacherName, setTeacherName] = useState(editing?.teacherName ?? teachers[0].name)
  // A missing teacher is added from the select's inline section (name and role), chosen,
  // and can be undone.
  const [teacherList, setTeacherList] = useState(teachers)
  const [newTeacher, setNewTeacher] = useState<{ name: string; role: string } | null>(null)
  const shownTeacher = useKept(newTeacher)
  const [newTeacherError, setNewTeacherError] = useState<string | null>(null)
  const [added, setAdded] = useState<{ name: string; previous: string } | null>(null)
  const addTeacher = () => {
    if (!newTeacher) return
    const name = newTeacher.name.trim().replace(/\s+/g, ' ')
    if (!name) return setNewTeacherError('Enter the teacher’s name.')
    if (teacherList.some((t) => t.name.toLowerCase() === name.toLowerCase())) return setNewTeacherError(`${name} is already in the list.`)
    setTeacherList((list) => [...list, { name, role: newTeacher.role.trim() }])
    setAdded({ name, previous: teacherName })
    setTeacherName(name)
    setNewTeacher(null)
  }
  const undoTeacher = () => {
    if (!added) return
    setTeacherList((list) => list.filter((t) => t.name !== added.name))
    setTeacherName(added.previous)
    setAdded(null)
  }
  const [comment, setComment] = useState(editing?.comment ?? '')

  const editingKey = editing ? `${editing.id}:${editing.comment}` : ''
  const [prevOpen, setPrevOpen] = useState(open)
  const [prevEditingKey, setPrevEditingKey] = useState(editingKey)
  if (open !== prevOpen || editingKey !== prevEditingKey) {
    setPrevOpen(open)
    setPrevEditingKey(editingKey)
    if (open) {
      if (editing) {
        setTeacherList((list) =>
          list.some((t) => t.name === editing.teacherName)
            ? list
            : [...list, { name: editing.teacherName, role: editing.role }],
        )
        setTeacherName(editing.teacherName)
        setComment(editing.comment)
      } else {
        setTeacherName(teachers[0].name)
        setComment('')
      }
      setNewTeacher(null)
      setNewTeacherError(null)
      setAdded(null)
    }
  }

  const role = teacherList.find((t) => t.name === teacherName)?.role ?? editing?.role ?? ''

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      title={editing ? 'Edit Teacher Comment' : 'Add Teacher Comment'}
      subtitle="Record feedback from a teacher about this student's academic record."
      footer={
        <>
          <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
          <Button
            type="button"
            variant="primary"
            disabled={!open || !comment.trim()}
            onClick={() => {
              if (!open) return
              const trimmed = comment.trim()
              if (!trimmed) return
              onSave({ teacherName, role, comment: trimmed })
            }}
          >
            {editing ? 'Save Changes' : 'Add Comment'}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-teacher`} className={labelClass}>
            Teacher <span className="text-brand-red">*</span>
          </label>
          <Select
            id={`${fieldId}-teacher`}
            value={teacherName}
            onChange={(v) => setTeacherName(v)}
            onCreate={(name) => {
              setNewTeacherError(null)
              setNewTeacher({ name, role: '' })
            }}
            createLabel={(typed) => <>Add &ldquo;{typed}&rdquo; as a teacher</>}
          >
            {teacherList.map((t) => (
              <option key={t.name} value={t.name}>{t.role ? <>{t.name} &middot; {t.role}</> : t.name}</option>
            ))}
          </Select>
          <CreateSection
            open={newTeacher !== null}
            title="New teacher"
            createLabel="Add teacher"
            error={newTeacherError}
            onCreate={addTeacher}
            onCancel={() => setNewTeacher(null)}
          >
            <label className="block space-y-1.5">
              <span className={labelClass}>Name</span>
              <input className={inputClass} value={shownTeacher?.name ?? ''} onChange={(e) => {
                  setNewTeacherError(null)
                  setNewTeacher((t) => t && { ...t, name: e.target.value })
                }} />
            </label>
            <label className="block space-y-1.5">
              <span className={labelClass}>Role</span>
              <input
                className={inputClass}
                placeholder="e.g. Class Teacher"
                value={shownTeacher?.role ?? ''}
                onChange={(e) => setNewTeacher((t) => t && { ...t, role: e.target.value })}
              />
            </label>
          </CreateSection>
          {added && !newTeacher && <AddedNote label={added.name} onUndo={undoTeacher} />}
        </div>

        <div className="space-y-1.5">
          <label htmlFor={`${fieldId}-comment`} className={labelClass}>
            Comment <span className="text-brand-red">*</span>
          </label>
          <TextArea
              id={`${fieldId}-comment`}
              value={comment}
              maxLength={COMMENT_LIMIT}
              onChange={(e) => setComment(e.target.value)}
              placeholder="Write the teacher's feedback or comment..."
              rows={6}
            />
        </div>
      </div>
    </SidePanel>
  )
}
