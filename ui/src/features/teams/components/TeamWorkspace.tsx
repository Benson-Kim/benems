import { useId } from 'react'
import { useSearchParams } from 'react-router-dom'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { useTeamSummary } from '../hooks/useTeamSummary'
import { teamViewLink, teamViewOf, type TeamView } from '../model/filters'
import { DutiesTab } from './DutiesTab'
import { MembersTab } from './MembersTab'
import { TasksTab } from './TasksTab'
import { TeamSummaryGrid } from './TeamSummaryGrid'

export function TeamWorkspace() {
  const tabsId = useId()
  const [params, setParams] = useSearchParams()
  const { data: summary } = useTeamSummary()
  const view = teamViewOf(params)
  const members = summary && summary.members.active + summary.members.on_leave + summary.members.inactive
  const tabs = [
    { value: 'members', label: 'Members', count: members },
    { value: 'duties', label: 'Duties', count: summary?.current_duties },
    { value: 'tasks', label: 'Tasks', count: summary?.tasks.open },
  ]
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Team and duties</h1>
        <p className="text-sm text-ink-soft">Adults on the team, the duties they hold and the tasks they own.</p>
      </div>
      <TeamSummaryGrid show="team" />
      <Tabs id={tabsId} aria-label="Team sections" items={tabs} value={view} onChange={(next) => setParams(teamViewLink(next as TeamView))} />
      <TabPanel id={tabsId} items={tabs} value={view}>
        {view === 'members' && <MembersTab />}
        {view === 'duties' && <DutiesTab />}
        {view === 'tasks' && <TasksTab />}
      </TabPanel>
      <InfoPanel title="A duty grants no access">
        <p>
          Duties and tasks record who is responsible. They never create a login or open any other record. Access comes only from an approved account role in
          Users &amp; Roles, and a team member may have no login at all.
        </p>
      </InfoPanel>
    </div>
  )
}
