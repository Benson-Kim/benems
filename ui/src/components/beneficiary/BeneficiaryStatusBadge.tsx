import { StatusPill } from '@/components/ui/StatusPill'
import { beneficiaryStatusStyles } from '@/lib/beneficiaryStatus'

const styles: Record<string, string> = beneficiaryStatusStyles

export function BeneficiaryStatusBadge({ status }: { status: string }) {
  return <StatusPill label={status} tone={styles[status] ?? styles.Inactive} />
}
