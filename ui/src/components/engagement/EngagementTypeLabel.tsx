import { Home, Phone, School, Users, type LucideIcon } from 'lucide-react'
import type { EngagementType } from '@/lib/engagement'

const typeIcons: Record<EngagementType, LucideIcon> = {
  'Home Visit': Home,
  'School Visit': School,
  'Phone Call': Phone,
  'Mentorship Session': Users,
}

interface Props {
  type: EngagementType
}

export function EngagementTypeLabel({ type }: Readonly<Props>) {
  const Icon = typeIcons[type] ?? Users
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <Icon className="size-4 text-ink-soft" />
      {type}
    </span>
  )
}
