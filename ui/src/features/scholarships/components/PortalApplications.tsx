import { useState } from 'react'
import { stacked } from '@/components/programme/cells'
import { Button } from '@/components/ui/Button'
import { StatusPill } from '@/components/ui/StatusPill'
import type { Column } from '@/components/ui/Table'
import { isServerApiMode } from '@/lib/apiMode'
import { formatDate } from '@/lib/dates'
import type { PortalApplication } from '../api/types'
import { usePortalScholarships } from '../hooks/usePortalScholarships'
import { checklistLabel, checklistStatuses, portalStates } from '../model/enums'
import { canWithdraw, cyclesToApplyTo, isWithGraduate } from '../model/viewModels'
import { PortalEligibilityDrawer } from './PortalEligibilityDrawer'
import { PortalPage } from './PortalPage'
import { PortalReviseApplicationDrawer } from './PortalReviseApplicationDrawer'
import { PortalStartApplicationDrawer } from './PortalStartApplicationDrawer'
import { PortalSubmitApplicationDrawer } from './PortalSubmitApplicationDrawer'
import { PortalWithdrawApplicationDrawer } from './PortalWithdrawApplicationDrawer'

const facts: Column<PortalApplication>[] = [
  { header: 'Cycle', accessor: (a) => stacked(a.cycle_label, a.reference_code) },
  { header: 'Course', accessor: (a) => a.course_label },
  { header: 'Sent', accessor: (a) => (a.received_on ? formatDate(a.received_on) : 'Not sent yet') },
  {
    header: 'Checklist',
    accessor: (a) => (
      <ul className="space-y-0.5 text-xs text-ink-soft">
        {a.checklist.map((item) => (
          <li key={item.item_key}>
            {checklistLabel(item.item_key)}: {checklistStatuses[item.status].label.toLowerCase()}
          </li>
        ))}
      </ul>
    ),
  },
  {
    header: 'State',
    accessor: (a) =>
      stacked(
        <StatusPill label={portalStates[a.state].label} tone={portalStates[a.state].tone} />,
        a.information_request ? (
          <span className="break-words whitespace-pre-wrap">KenyaHELP asked: {a.information_request}</span>
        ) : (
          a.withdrawal_reason && <span className="break-words whitespace-pre-wrap">{a.withdrawal_reason}</span>
        ),
      ),
  },
]

type Opened = { kind: 'start' } | { kind: 'revise' | 'submit' | 'withdraw' | 'result'; id: string }

export function PortalApplications() {
  const portal = usePortalScholarships()
  const [opened, setOpened] = useState<Opened | null>(null)
  const { access, cacheId, applications, list } = portal
  const canWrite = !access.isPreview
  const cycles = cyclesToApplyTo(portal.openCycles, applications)
  // A cycle applied to on an unread page would otherwise look free.
  const canStart = canWrite && !list.hasNextPage && cycles.length > 0
  const close = () => setOpened(null)
  const chosen = opened && opened.kind !== 'start' ? applications.find((a) => a.id === opened.id) : undefined
  const drawer = { access, cacheId, onClose: close }

  const columns: Column<PortalApplication>[] = canWrite
    ? [
        ...facts,
        {
          header: '',
          align: 'right',
          accessor: (a) => (
            <span className="inline-flex flex-wrap justify-end gap-2">
              {isWithGraduate(a.state) && (
                <>
                  <Button size="sm" onClick={() => setOpened({ kind: 'revise', id: a.id })}>
                    Change
                  </Button>
                  <Button size="sm" variant="primary" onClick={() => setOpened({ kind: 'submit', id: a.id })}>
                    Send
                  </Button>
                </>
              )}
              {isServerApiMode && a.received_on && (
                <Button size="sm" onClick={() => setOpened({ kind: 'result', id: a.id })}>
                  Eligibility
                </Button>
              )}
              {canWithdraw(a.state) && (
                <Button size="sm" onClick={() => setOpened({ kind: 'withdraw', id: a.id })}>
                  Withdraw
                </Button>
              )}
            </span>
          ),
        },
      ]
    : facts

  return (
    <>
      <PortalPage
        title="Apply for a scholarship"
        intro="Start a PSS application. It is kept as a draft you can change until you send it to KenyaHELP."
        portal={portal}
        columns={columns}
        emptyMessage="You have not started an application yet."
        onChooseGraduate={close}
        actions={
          canWrite && (
            <Button variant="primary" disabled={!canStart} onClick={() => setOpened({ kind: 'start' })}>
              Start an application
            </Button>
          )
        }
        notice={
          canWrite &&
          list.isSuccess &&
          cycles.length === 0 && <p className="text-sm text-ink-soft">There is no open scholarship cycle you have not applied to yet.</p>
        }
      />
      {canWrite && opened?.kind === 'start' && <PortalStartApplicationDrawer {...drawer} cycles={cycles} />}
      {canWrite && chosen && opened?.kind === 'revise' && <PortalReviseApplicationDrawer key={chosen.id} {...drawer} application={chosen} />}
      {canWrite && chosen && opened?.kind === 'submit' && <PortalSubmitApplicationDrawer key={chosen.id} {...drawer} application={chosen} />}
      {canWrite && chosen && opened?.kind === 'result' && <PortalEligibilityDrawer key={chosen.id} access={access} application={chosen} onClose={close} />}
      {canWrite && chosen && opened?.kind === 'withdraw' && <PortalWithdrawApplicationDrawer key={chosen.id} {...drawer} application={chosen} />}
    </>
  )
}
