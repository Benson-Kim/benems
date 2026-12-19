import { inputClass, labelClass } from '@/lib/formStyles'
import type { PortalGraduate } from '@/lib/portal'

interface Props {
  graduates: readonly PortalGraduate[]
  value: string
  onChange: (graduateId: string) => void
}

export function PreviewAs({ graduates, value, onChange }: Props) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>Preview the portal as</span>
      <select className={inputClass} value={value} onChange={(e) => onChange(e.target.value)}>
        {graduates.map((g) => (
          <option key={g.id} value={g.id}>
            {g.name}
          </option>
        ))}
      </select>
    </label>
  )
}
