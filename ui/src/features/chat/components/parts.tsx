import { formatDateTime } from '@/lib/dates'

export function When({ at }: Readonly<{ at: string }>) {
  return <time dateTime={at}>{formatDateTime(at)}</time>
}

/** What staff must keep in mind wherever a donor reads or listens along. It cannot be closed. */
export function DonorNotice() {
  return (
    <p role="note" className="rounded-lg bg-warning/10 px-3 py-2 text-sm text-ink">
      This conversation is for a donor, whose own people can read it and join its calls. Nobody reviews what is written, said or shown here. Do not name a
      graduate or any other beneficiary, and share nothing that has not been published.
    </p>
  )
}

/** Groups of digits, read the same way by both people. */
export function Digits({ groups }: Readonly<{ groups: readonly string[] }>) {
  return (
    <p className="grid grid-cols-3 gap-x-4 gap-y-2 rounded-lg bg-surface-muted p-4 text-center font-mono text-base text-ink sm:grid-cols-4">
      {groups.map((group, at) => (
        <span key={at}>{group}</span>
      ))}
    </p>
  )
}
