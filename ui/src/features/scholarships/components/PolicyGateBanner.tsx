import { Info } from 'lucide-react'
import { policyNotice } from '../model/viewModels'

/** Shown only while the server says final decisions are switched off. */
export function PolicyGateBanner({ decisionsEnabled }: Readonly<{ decisionsEnabled: boolean }>) {
  const notice = policyNotice(decisionsEnabled)
  if (!notice) return null
  return (
    <div role="note" className="flex items-start gap-2.5 rounded-lg bg-action/5 px-4 py-3.5 text-sm text-ink-soft">
      <Info className="mt-0.5 size-4 shrink-0 text-action" aria-hidden="true" />
      <p>{notice}</p>
    </div>
  )
}
