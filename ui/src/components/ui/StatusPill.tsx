interface Props {
  label: string
  tone?: string
}

const fallbackTone = 'bg-surface-muted text-ink-soft'

export function StatusPill({ label, tone }: Readonly<Props>) {
  if (!label) return null
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2 py-0.5 text-[0.6875rem] font-medium ${tone || fallbackTone}`}>
      <span className="size-1.5 shrink-0 rounded-full bg-current" aria-hidden="true" />
      {label}
    </span>
  )
}
