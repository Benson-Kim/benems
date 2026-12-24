import { AlarmClock, BadgeCheck, CalendarOff, HeartHandshake, ListTodo, UserCheck, UsersRound } from 'lucide-react'
import { StatTile } from '@/components/dashboard/StatTile'
import { useTeamSummary } from '../hooks/useTeamSummary'
import { counted } from '../model/viewModels'
import { LoadFailure } from './parts'

/** The figures above a list, counted by the server over what this person may see. */
export function TeamSummaryGrid({ show }: Readonly<{ show: 'team' | 'volunteers' }>) {
  const { data, isError, isFetching, refetch } = useTeamSummary()
  if (isError) return <LoadFailure message="Summary figures could not be loaded." retry={refetch} busy={isFetching} />
  const value = (figure: number | undefined) => figure ?? '—'
  if (show === 'volunteers') {
    const volunteers = data?.volunteers
    return (
      <div className="grid gap-4 sm:grid-cols-3">
        <StatTile label="Active volunteers" value={value(volunteers?.active)} hint={volunteers ? `${volunteers.total} on the roster` : 'On the roster'} icon={HeartHandshake} />
        <StatTile label="Case owners" value={value(volunteers?.case_owners)} hint="Active, able to hold a caseload" icon={UserCheck} />
        <StatTile label="On leave" value={value(volunteers?.on_leave)} hint="Not taking new cases" icon={CalendarOff} />
      </div>
    )
  }
  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      <StatTile
        label="Active members"
        value={value(data?.members.active)}
        hint={data ? `${data.members.on_leave} on leave, ${data.members.without_login} with no login` : 'Members with no end date'}
        icon={UsersRound}
      />
      <StatTile label="Current duties" value={value(data?.current_duties)} hint="Organisation, school or event scope" icon={BadgeCheck} />
      <StatTile
        label="Open tasks"
        value={value(data?.tasks.open)}
        hint={data ? counted(data.tasks.blocked, 'task blocked', 'tasks blocked') : 'To do, in progress or blocked'}
        icon={ListTodo}
      />
      <StatTile label="Overdue" value={value(data?.tasks.overdue)} hint="A task with no due date is never overdue" icon={AlarmClock} />
    </div>
  )
}
