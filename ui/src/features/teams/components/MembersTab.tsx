import { Plus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { useTeamMembers } from '../hooks/useTeamMembers'
import { MemberList } from './MemberList'
import { useMemberActions } from './useMemberActions'

export function MembersTab() {
  const source = useTeamMembers()
  const actions = useMemberActions()
  return (
    <MemberList what="team members" source={source} actions={actions}>
      {actions.canAdd && (
        <Button variant="primary" onClick={actions.add}>
          <Plus className="size-4" aria-hidden="true" />
          Add team member
        </Button>
      )}
    </MemberList>
  )
}
