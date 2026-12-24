import { useState } from 'react'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import type { Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { PortalApplication } from '../api/types'
import { usePortalScholarships } from '../hooks/usePortalScholarships'
import { portalAwardStates, portalStates } from '../model/enums'
import { awardAmount } from '../model/viewModels'
import { PortalAwardHistoryDrawer } from './PortalAwardHistoryDrawer'
import { PortalPage } from './PortalPage'

const period = ({ award }: PortalApplication) => {
  if (!award) return 'No award'
  if (!award.starts_on && !award.ends_on) return 'Dates not set yet'
  return `${award.starts_on ? formatDate(award.starts_on) : 'Start not set'} to ${award.ends_on ? formatDate(award.ends_on) : 'end not set'}`
}

const facts: Column<PortalApplication>[] = [
  { header: 'Cycle', accessor: (a) => a.cycle_label },
  { header: 'Course', accessor: (a) => a.course_label },
  { header: 'Application', accessor: (a) => <StatusPill label={portalStates[a.state].label} tone={portalStates[a.state].tone} /> },
  {
    header: 'Award',
    accessor: (a) => (a.award ? <StatusPill label={portalAwardStates[a.award.state].label} tone={portalAwardStates[a.award.state].tone} /> : 'No award'),
  },
  { header: 'Amount', accessor: (a) => (a.award ? awardAmount(a.award) : '') },
  { header: 'Award period', accessor: period },
]

export function PortalAwards() {
  const portal = usePortalScholarships()
  const [openId, setOpenId] = useState<string | null>(null)
  const open = portal.applications.find((a) => a.id === openId)
  const columns: Column<PortalApplication>[] = [
    ...facts,
    {
      header: '',
      align: 'right',
      accessor: (a) => (
        <Button size="sm" onClick={() => setOpenId(a.id)}>
          Award history
        </Button>
      ),
    },
  ]
  return (
    <>
      <PortalPage
        title="My awards"
        intro="Your scholarship applications and any award that came from them. Open one to see every change to its award."
        portal={portal}
        columns={columns}
        emptyMessage="You have no scholarship applications yet."
        onChooseGraduate={() => setOpenId(null)}
      />
      {open && <PortalAwardHistoryDrawer key={open.id} application={open} onClose={() => setOpenId(null)} />}
    </>
  )
}
