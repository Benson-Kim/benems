export const beneficiaryStatuses = [
  'Active',
  'On Hold',
  'Needs Follow-up',
  'Graduated Secondary',
  'Awaiting Placement',
  'Transferred',
  'Inactive',
] as const

export type BeneficiaryStatus = (typeof beneficiaryStatuses)[number]

export const beneficiaryStatusStyles: Record<BeneficiaryStatus, string> = {
  Active: 'bg-success/10 text-success',
  'On Hold': 'bg-warning/10 text-warning',
  'Needs Follow-up': 'bg-danger/10 text-danger',
  'Graduated Secondary': 'bg-violet-100 text-violet-700',
  'Awaiting Placement': 'bg-danger/10 text-danger',
  Transferred: 'bg-teal-100 text-teal-700',
  Inactive: 'bg-surface-muted text-ink-soft',
}

export const trackedStatuses: readonly BeneficiaryStatus[] = ['Active', 'Needs Follow-up', 'On Hold']
