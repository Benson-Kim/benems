import { labelClass } from '@/lib/formStyles'
import type { PortalGraduate } from '@/lib/portal'
import { Select } from '@/components/ui/Select'

interface Props {
  graduates: readonly PortalGraduate[]
  value: string
  onChange: (graduateId: string) => void
}

export function PreviewAs({ graduates, value, onChange }: Readonly<Props>) {
  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>Preview the portal as</span>
      <Select value={value} onChange={(v) => onChange(v)}>
        {graduates.map((g) => (
          <option key={g.id} value={g.id}>
            {g.name}
          </option>
        ))}
      </Select>
    </label>
  )
}
