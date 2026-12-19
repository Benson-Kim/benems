import { useState } from 'react'
import { DateField } from '@/components/ui/DateField'
import { Checkbox } from '@/components/ui/Toggles'
import { localTodayIso } from '@/lib/dates'
import { labelClass } from '@/lib/formStyles'
import { Select } from '@/components/ui/Select'

const staff = ['Grace Wanjiku', 'Peter Otieno', 'Mary Achieng']

export function FollowUpReminder() {
  const [enabled, setEnabled] = useState(false)

  return (
    <div className="space-y-3">
      <Checkbox checked={enabled} onChange={(e) => setEnabled(e.target.checked)} label="Set a reminder for follow-up" />

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label className={labelClass}>Reminder Date</label>
          <DateField aria-label="Reminder date" disabled={!enabled} min={localTodayIso()} />
        </div>
        <div className="space-y-1.5">
          <label className={labelClass}>Reminder To</label>
          <div className="relative">
            <Select disabled={!enabled} defaultValue="">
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
