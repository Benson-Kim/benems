import { Link } from 'react-router-dom'
import { Loaded } from '@/components/records/Loaded'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { useSignedInUser } from '@/lib/session'
import type { OwnWorkspace } from '../api/types'
import { useOwnWorkspaces } from '../hooks/queries'
import { hrefOf } from '../model/choosing'
import { wordsOf } from '../model/words'

function Choice({ one, isInUse }: Readonly<{ one: OwnWorkspace; isInUse: boolean }>) {
  return (
    <li>
      <Link
        to={hrefOf(one.slug)}
        state={{ grantId: one.grant_id }}
        aria-current={isInUse ? 'true' : undefined}
        className="flex items-start justify-between gap-3 rounded-lg border border-line px-3 py-2.5 hover:border-action aria-[current=true]:border-action"
      >
        <span className="min-w-0">
          <span className="block wrap-break-word text-sm font-medium text-ink">{one.name}</span>
          <span className="block text-xs text-ink-soft">
            {one.code}, {one.office ? wordsOf(one.office) : one.role}
            {one.valid_until && `, until ${formatDate(one.valid_until)}`}
          </span>
        </span>
        <span className="flex shrink-0 gap-1.5">
          {one.is_safeguarding_compartment && <StatusPill label="Safeguarding" />}
          {isInUse && <StatusPill label="In use" tone="bg-action/10 text-action" />}
        </span>
      </Link>
    </li>
  )
}

/** The committees someone sits on. Opening one puts this tab under that committee's access and no other tab. */
export function CompartmentSwitcher({ emptyMessage = 'You do not sit on any committee.' }: Readonly<{ emptyMessage?: string }>) {
  const { activeGrantId } = useSignedInUser()
  const own = useOwnWorkspaces()
  return (
    <Loaded query={own} what="Your committees">
      {(all) => {
        const seats = all.filter((one) => !one.is_guest)
        if (seats.length === 0) return <p className="text-sm text-ink-soft">{emptyMessage}</p>
        return (
          <nav aria-label="Your committees">
            <ul className="grid gap-2 sm:grid-cols-2">
              {seats.map((one) => (
                <Choice key={one.grant_id} one={one} isInUse={one.grant_id === activeGrantId} />
              ))}
            </ul>
          </nav>
        )
      }}
    </Loaded>
  )
}
