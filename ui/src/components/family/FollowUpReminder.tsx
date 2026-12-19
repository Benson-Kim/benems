import { useState } from 'react'
import { CalendarDays, ChevronDown } from 'lucide-react'
import { inputClass, labelClass } from '@/lib/formStyles'

const staff = ['Grace Wanjiku', 'Peter Otieno', 'Mary Achieng']

export function FollowUpReminder() {
  const [enabled, setEnabled] = useState(false)

  return (
    <div className="space-y-3">
      <label className="flex items-center gap-2 text-sm font-medium text-ink">
        <input
          type="checkbox"
          checked={enabled}
          onChange={(e) => setEnabled(e.target.checked)}
          className="size-4 rounded border-line text-action focus:ring-action"
        />
        Set a reminder for follow-up
      </label>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="space-y-1.5">
          <label className={labelClass}>Reminder Date</label>
          <div className="relative">
            <input
              type="text"
              disabled={!enabled}
              readOnly
              placeholder="Select date"
              className={`${inputClass} pr-10`}
            />
            <CalendarDays className="pointer-events-none absolute right-3.5 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
          </div>
        </div>
        <div className="space-y-1.5">
          <label className={labelClass}>Reminder To</label>
          <div className="relative">
            <select disabled={!enabled} defaultValue="" className={`${inputClass} appearance-none pr-10`}>
              <option value="" disabled>Select staff member</option>
              {staff.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
            <ChevronDown className="pointer-events-none absolute right-3.5 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
          </div>
        </div>
      </div>
    </div>
  )
}
