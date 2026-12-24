import { BeneficiaryHeader } from './BeneficiaryHeader'
import { beneficiaryCode, beneficiaryStore } from '@/lib/beneficiaryList'
import type { ResolvedBeneficiaryHeader } from '@/lib/beneficiaryProfileStore'

/**
 * Header for pages reachable without Beneficiaries access (education records for a school liaison):
 * the full profile header when the actor may see it, otherwise only the beneficiary ID, never
 * the name, school or county.
 */
export function BeneficiaryRecordHeader({
  beneficiaryId,
  header,
}: {
  beneficiaryId: string
  header: ResolvedBeneficiaryHeader | null
}) {
  if (header) {
    return (
      <BeneficiaryHeader
        name={header.name}
        initials={header.initials}
        status={header.status}
        typeBadge={header.typeBadge}
        id={header.id}
        info={header.info}
        showActions={false}
      />
    )
  }
  const record = beneficiaryStore.get(beneficiaryId)
  return (
    <section aria-label="Beneficiary" className="rounded-xl border border-line bg-surface px-4 py-3 text-sm text-ink-soft">
      Beneficiary ID: <span className="break-all font-medium text-ink">{record ? beneficiaryCode(record) : beneficiaryId}</span>
    </section>
  )
}
