import { useState } from 'react'
import type { PortalAccess, PortalApplication } from '../api/types'
import { usePortalMutations } from '../hooks/usePortalScholarships'
import { changeProblem, MAX_REASON, portalChangeOf } from '../model/validation'
import { TextField } from './parts'
import { CourseField, PortalDrawer } from './PortalDrawer'

interface Props {
  access: PortalAccess
  cacheId: string
  application: PortalApplication
  onClose: () => void
}

export function PortalReviseApplicationDrawer({ access, cacheId, application, onClose }: Readonly<Props>) {
  const form = usePortalMutations(access, cacheId)
  const [newCourse, setCourse] = useState<string | null>(null)
  const course = newCourse ?? application.course_label
  const [note, setNote] = useState('')
  const submit = () => {
    const problem = changeProblem({ course, note })
    if (problem) {
      form.refuse(problem)
      return
    }
    form.revise(application, portalChangeOf(application.course_label, { course, note }), onClose)
  }
  return (
    <PortalDrawer
      title="Change your application"
      subtitle={`${application.cycle_label}, ${application.reference_code}`}
      action="Save change"
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      {application.information_request && (
        <p className="rounded-lg bg-warning/10 px-3 py-2 text-sm break-words whitespace-pre-wrap text-ink">
          KenyaHELP asked: {application.information_request}
        </p>
      )}
      <CourseField value={course} onChange={setCourse} />
      <TextField
        label="What did you change or add?"
        hint="Answer anything KenyaHELP asked for here. Reviewers read this note. It is saved now, and reviewed once you send the application."
        value={note}
        onChange={setNote}
        maxLength={MAX_REASON}
      />
    </PortalDrawer>
  )
}
