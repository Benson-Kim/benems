import { Plus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { useVolunteers } from '../hooks/useVolunteers'
import type { VolunteerRole } from '../model/enums'
import { MemberList } from './MemberList'
import { TeamSummaryGrid } from './TeamSummaryGrid'
import { useMemberActions } from './useMemberActions'

const NEW_VOLUNTEER_ROLES: readonly VolunteerRole[] = ['Case Owner']

export function VolunteersWorkspace() {
  const source = useVolunteers()
  const actions = useMemberActions(NEW_VOLUNTEER_ROLES)
  const { archived } = source.filters
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">{archived ? 'Archived volunteers' : 'Volunteers'}</h1>
          <p className="text-sm text-ink-soft">
            {archived ? 'Volunteers who left the current list.' : 'Case owners, mentors and tutors, with the duties and tasks they hold.'}
          </p>
        </div>
        {actions.canAdd && (
          <Button variant="primary" onClick={actions.add}>
            <Plus className="size-4" aria-hidden="true" />
            Add volunteer
          </Button>
        )}
      </div>
      <TeamSummaryGrid show="volunteers" />
      <MemberList what="volunteers" source={source} actions={actions} />
    </div>
  )
}
