import { Link } from 'react-router-dom'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { useSignedInUser } from '@/lib/session'
import { useGrantedPlaces } from '../hooks/queries'
import { placeHref } from '../model/viewModels'

/** Retreat days and sessions somebody runs without being given the event around them. The list above cannot show those. */
export function GrantedPlaces() {
  const { scope } = useSignedInUser()
  const { data: places = [] } = useGrantedPlaces(!scope.some(({ kind }) => kind === 'ORGANIZATION'))
  if (!places.length) return null
  return (
    <InfoPanel title="Retreat days and sessions open to you">
      <ul className="space-y-1">
        {places.map((place) => (
          <li key={place.id}>
            <Link to={placeHref(place)} className="font-medium text-action hover:underline">
              {place.name}
            </Link>
          </li>
        ))}
      </ul>
    </InfoPanel>
  )
}
