import { useId, useState } from 'react'
import { DateField } from '@/components/ui/DateField'
import { Checkbox } from '@/components/ui/Toggles'
import { localTodayIso } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import { Select } from '@/components/ui/Select'
import { useSignedInUser } from '@/lib/session'
import { useTeamMembers } from '@/lib/teamMembers'

export interface FollowUpReminderValue {
  enabled: boolean
  date: string
  assignee: string
}

interface Props {
  value?: FollowUpReminderValue
  onChange?: (next: FollowUpReminderValue) => void
}

const emptyReminder: FollowUpReminderValue = { enabled: false, date: '', assignee: '' }

export function FollowUpReminder({ value, onChange }: Readonly<Props>) {
  const user = useSignedInUser()
  const members = useTeamMembers()
  const baseId = useId()
  const [own, setOwn] = useState<FollowUpReminderValue>(emptyReminder)
  const current = value ?? own

  const staff = Array.from(
    new Set([current.assignee, user.name, ...members.filter((m) => !m.archivedAt).map((m) => m.name)].filter(Boolean)),
  )

  const update = (patch: Partial<FollowUpReminderValue>) => {
    const next = { ...current, ...patch }
    if (!value) setOwn(next)
    onChange?.(next)
  }

  return (
    <div className="space-y-3">
      <Checkbox
        checked={current.enabled}
        onChange={(e) => update({ enabled: e.target.checked })}
        label="Set a reminder for follow-up"
      />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label htmlFor={`${baseId}-date`} className={labelClass}>Reminder Date</label>
          <DateField
            id={`${baseId}-date`}
            disabled={!current.enabled}
            min={localTodayIso()}
            value={current.date}
            onChange={(iso) => update({ date: iso })}
          />
        </div>
        <div className="space-y-1.5">
          <label htmlFor={`${baseId}-assignee`} className={labelClass}>Reminder To</label>
          <div className="relative">
            <Select
              id={`${baseId}-assignee`}
              disabled={!current.enabled}
              value={current.assignee}
              onChange={(v) => update({ assignee: v })}
            >
              <option value="" disabled>Select staff member</option>
              {staff.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </Select>
          </div>
        </div>
      </div>
    </div>
  )
}
