interface BeneficiaryIdentityProps {
  initials: string
  name: string
  detail: string
}

export function BeneficiaryIdentity({ initials, name, detail }: BeneficiaryIdentityProps) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-action/10 text-[0.6875rem] font-bold text-brand-navy">
        {initials}
      </span>
      <div className="min-w-0">
        <p className="truncate text-sm font-medium text-ink">{name}</p>
        <p className="truncate text-[0.6875rem] text-ink-soft">{detail}</p>
      </div>
    </div>
  )
}
