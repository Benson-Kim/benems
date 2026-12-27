import { KeyRound } from 'lucide-react'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { useAcceptKeys } from '../hooks/useRoomSteps'

interface Props {
  person: { id: string; name: string }
  /** Their numbers were compared before this device came. */
  wasCompared: boolean
  onCompare: () => void
}

export function KeyChangeBanner({ person, wasCompared, onCompare }: Readonly<Props>) {
  const { form, accept } = useAcceptKeys()
  return (
    <div role="alert" className="space-y-3 rounded-lg border border-warning/40 bg-warning/10 p-4 text-sm text-ink">
      <p className="flex items-start gap-2">
        <KeyRound className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden="true" />
        <span>
          <bdi>{person.name}</bdi> has a new device. That is normal after getting a new phone or browser. To be sure it is theirs, compare numbers with them by phone or in person.
          {wasCompared && ' You compared numbers with them before. If you accept without comparing, they no longer count as compared.'}
        </span>
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" disabled={form.busy} onClick={onCompare}>
          Compare numbers
        </Button>
        <Button size="sm" disabled={form.busy} onClick={() => accept(person.id, null)}>
          Accept without comparing
        </Button>
      </div>
      <ErrorNote message={form.error} />
    </div>
  )
}
