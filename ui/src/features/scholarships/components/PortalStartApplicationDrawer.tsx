import { useState } from 'react'
import { Select } from '@/components/ui/Select'
import { formatDate } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import type { OpenCycle, PortalAccess } from '../api/types'
import { usePortalMutations } from '../hooks/usePortalScholarships'
import { newApplicationProblem } from '../model/validation'
import { CourseField, PortalDrawer } from './PortalDrawer'

interface Props {
  access: PortalAccess
  cacheId: string
  cycles: readonly OpenCycle[]
  onClose: () => void
}

export function PortalStartApplicationDrawer({ access, cacheId, cycles, onClose }: Readonly<Props>) {
  const form = usePortalMutations(access, cacheId)
  const [chosen, setChosen] = useState('')
  const [course, setCourse] = useState('')
  const cycle = cycles.find((c) => c.id === chosen) ?? cycles[0]
  const submit = () => {
    const input = { cycleId: cycle?.id ?? '', course }
    const problem = newApplicationProblem(input)
    if (problem) form.refuse(problem)
    else form.start({ cycle_id: input.cycleId, course_label: course.trim() }, onClose)
  }
  return (
    <PortalDrawer
      title="Start an application"
      subtitle="It is saved as a draft. You can change it until you send it."
      action="Save as draft"
      canSubmit={cycle !== undefined}
      form={form}
      onSubmit={submit}
      onClose={onClose}
    >
      {cycle ? (
        <>
          <label className="block space-y-1.5">
            <span className={labelClass}>Scholarship cycle</span>
            <Select value={cycle.id} disabled={form.busy} onChange={setChosen}>
              {cycles.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.label}
                </option>
              ))}
            </Select>
          </label>
          {cycle.closes_on && <p className="text-sm text-ink-soft">Send it by {formatDate(cycle.closes_on)}.</p>}
          <CourseField value={course} onChange={setCourse} />
        </>
      ) : (
        <p className="text-sm text-ink-soft">There is no open scholarship cycle you have not applied to yet.</p>
      )}
    </PortalDrawer>
  )
}
