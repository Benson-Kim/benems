import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Table, type Column } from '@/components/ui/Table'
import { SidePanel } from '@/components/ui/SidePanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { PreviewAs } from '@/components/portal/PreviewAs'
import { formatDate } from '@/lib/dates'
import { portalGraduates } from '@/lib/portal'
import { myApplications, myAwardHistory, type PortalApplication, type PortalAward } from '@/lib/myScholarships'
import { Button } from '@/components/ui/Button'

const period = (award: PortalAward | null) => {
  if (!award) return 'No award'
  if (!award.start && !award.end) return 'Dates not set yet'
  return `${award.start ? formatDate(award.start) : 'Start not set'} to ${award.end ? formatDate(award.end) : 'end not set'}`
}

function HistoryPanel({ graduateId, application, onClose }: { graduateId: string; application: PortalApplication; onClose: () => void }) {
  const { data = [], isPending, isError } = useQuery({
    queryKey: ['my-award-history', graduateId, application.id],
    queryFn: () => myAwardHistory(graduateId, application.id),
  })

  return (
    <SidePanel
      open
      onClose={onClose}
      title="Award history"
      subtitle={`${application.cycle}, ${application.course}`}
      footer={
        <Button type="button" onClick={onClose}>
          Close
        </Button>
      }
    >
      {isError ? (
        <p className="text-sm text-danger">This award history could not be loaded. Try again shortly.</p>
      ) : isPending ? (
        <p className="text-sm text-ink-soft">Loading…</p>
      ) : data.length === 0 ? (
        <p className="text-sm text-ink-soft">
          There is no award on this application yet. If it is approved, every change to the award is listed here, oldest first.
        </p>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-ink-soft">Oldest first. Earlier entries are kept when the award changes.</p>
          <ol className="space-y-3">
            {data.map((event, i) => (
              <li key={i} className="rounded-lg border border-line px-3 py-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <StatusPill label={event.status.label} tone={event.status.tone} />
                  <span className="text-sm text-ink-soft">{formatDate(event.on)}</span>
                </div>
                {event.reason && <p className="mt-1 whitespace-pre-wrap text-sm text-ink">{event.reason}</p>}
              </li>
            ))}
          </ol>
        </div>
      )}
    </SidePanel>
  )
}

export function MyAwards() {
  const [graduates] = useState(portalGraduates)
  const [graduateId, setGraduateId] = useState(() => graduates[0]?.id ?? '')
  const [open, setOpen] = useState<PortalApplication | null>(null)
  const { data = [], isPending, isError } = useQuery({ queryKey: ['my-scholarships', graduateId], queryFn: () => myApplications(graduateId) })

  const columns: Column<PortalApplication>[] = [
    { header: 'Cycle', accessor: (a) => a.cycle, sortValue: (a) => a.cycle },
    { header: 'Course', accessor: (a) => a.course, sortValue: (a) => a.course },
    { header: 'Application', accessor: (a) => <StatusPill label={a.status.label} tone={a.status.tone} />, sortValue: (a) => a.status.label },
    {
      header: 'Award',
      accessor: (a) => (a.award ? <StatusPill label={a.award.status.label} tone={a.award.status.tone} /> : 'No award'),
      sortValue: (a) => a.award?.status.label,
    },
    { header: 'Award period', accessor: (a) => period(a.award), sortValue: (a) => a.award?.start },
    {
      header: '',
      align: 'right',
      accessor: (a) => (
        <Button type="button" onClick={() => setOpen(a)}>
          Award history
        </Button>
      ),
    },
  ]
  const paged = usePagedRows(data, 'applications', columns)

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">My awards</h1>
          <p className="text-sm text-ink-soft">Your scholarship applications and any award that came from them. Open one to see every change to its award.</p>
        </div>
        <PreviewAs
          graduates={graduates}
          value={graduateId}
          onChange={(id) => {
            setGraduateId(id)
            setOpen(null)
            paged.firstPage()
          }}
        />
      </div>
      {isError ? (
        <p className="text-sm text-danger">Your applications could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table columns={columns} rows={paged.rows} {...paged.sortProps} rowKey={(a) => a.id} loading={isPending} emptyMessage="You have no scholarship applications yet." />
          {paged.pagination}
        </div>
      )}
      {open && <HistoryPanel key={open.id} graduateId={graduateId} application={open} onClose={() => setOpen(null)} />}
    </div>
  )
}
