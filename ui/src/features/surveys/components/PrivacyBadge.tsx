import { StatusPill } from '@/components/ui/StatusPill'
import type { Campaign } from '../api/types'
import { privacyOf } from '../model/privacy'

/** How well the results protect the people who answer, with the reason in words where there is room for it. */
export function PrivacyBadge({ campaign, audience, isExplained = false }: Readonly<{ campaign: Campaign; audience?: number; isExplained?: boolean }>) {
  const { label, detail, tone } = privacyOf(campaign, audience)
  const pill = <StatusPill label={label} tone={tone} />
  if (!isExplained) return pill
  return (
    <div className="flex flex-wrap items-center gap-2">
      {pill}
      <p className="text-sm text-ink-soft">{detail}</p>
    </div>
  )
}
