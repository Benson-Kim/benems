interface Props {
  label: string
  tone: string
}

export function StatusPill({ label, tone }: Props) {
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ${tone}`}>
      <span className="size-1.5 rounded-full bg-current" />
      {label}
    </span>
  )
}
