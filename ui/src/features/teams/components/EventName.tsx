import { Link } from 'react-router-dom'
import { isServerApiMode } from '@/lib/apiMode'
import { eventLink } from '@/lib/events'
import { canAccessSection } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

/** An event's name, linked to its page when that page exists and is open to this person. */
export function EventName({ id, name }: Readonly<{ id: string; name: string }>) {
  const user = useSignedInUser()
  const href = isServerApiMode ? `/events/${encodeURIComponent(id)}` : eventLink(id)?.href
  if (!href || !canAccessSection(user, 'Events')) return <span className="font-medium text-ink">{name}</span>
  return (
    <Link to={href} className="font-medium text-action hover:underline">
      {name}
    </Link>
  )
}
