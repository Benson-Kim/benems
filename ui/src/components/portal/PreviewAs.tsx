import { labelClass } from '@/lib/formStyles'
import { can } from '@/lib/permissions'
import type { PortalGraduate } from '@/lib/portal'
import { useSignedInUser } from '@/lib/session'
import { Select } from '@/components/ui/Select'

interface Props {
  graduates: readonly PortalGraduate[]
  value: string
  onChange: (graduateId: string) => void
}

export function PreviewAs({ graduates, value, onChange }: Readonly<Props>) {
  const user = useSignedInUser()
  if (!can(user, 'portal.preview')) return null

  const nameCounts = new Map<string, number>()
  for (const g of graduates) {
    const key = g.name.trim().toLowerCase()
    nameCounts.set(key, (nameCounts.get(key) ?? 0) + 1)
  }

  return (
    <label className="block space-y-1.5">
      <span className={labelClass}>Preview the portal as</span>
      <Select value={value} disabled={graduates.length === 0} onChange={(v) => onChange(v)}>
        {graduates.length === 0 ? (
          <option value="">No active graduates</option>
        ) : (
          graduates.map((g) => {
            const duplicate = (nameCounts.get(g.name.trim().toLowerCase()) ?? 0) > 1
            return (
              <option key={g.id} value={g.id}>
                {duplicate ? `${g.name} (${g.id})` : g.name}
              </option>
            )
          })
        )}
      </Select>
    </label>
  )
}
