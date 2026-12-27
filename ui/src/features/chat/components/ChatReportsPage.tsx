import { useState } from 'react'
import { FormDrawer } from '@/components/records/FormDrawer'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { ErrorNote, Field, LoadMore, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { formatDateTime } from '@/lib/dates'
import { useSignedInUser } from '@/lib/session'
import type { MinorPolicy, Report, ReportStatus, ReportSummary } from '../api/types'
import { useChannelPolicies, useReports } from '../hooks/queries'
import { useCaseSteps } from '../hooks/useCaseSteps'
import { MINOR_POLICIES, policyStatus, REPORT_STATUSES } from '../model/words'
import { When } from './parts'
import { ReportPanel } from './ReportPanel'

const MAX_ASSESSMENT = 120
const STATUSES = Object.keys(REPORT_STATUSES) as ReportStatus[]
const POLICIES = Object.keys(MINOR_POLICIES) as MinorPolicy[]

function ProposePolicyDrawer({ onClose }: Readonly<{ onClose: () => void }>) {
  const { form, proposePolicy } = useCaseSteps('change how minors take part')
  const [choice, setChoice] = useState<MinorPolicy>('guardian_only')
  const [assessment, setAssessment] = useState('')
  const submit = () => (assessment.trim() ? proposePolicy(choice, assessment.trim(), onClose) : form.refuse('Say where the impact assessment is kept.'))
  return (
    <FormDrawer title="Propose a change" submitLabel="Propose" form={form} onSubmit={submit} onClose={onClose}>
      <Field label="Someone under eighteen writes">
        <Select value={choice} onChange={(value) => setChoice(value as MinorPolicy)}>
          {POLICIES.map((one) => (
            <option key={one} value={one}>
              {MINOR_POLICIES[one]}
            </option>
          ))}
        </Select>
      </Field>
      <TextField label="Where the data protection impact assessment is kept" value={assessment} maxLength={MAX_ASSESSMENT} onChange={setAssessment} />
      <p className="text-sm text-ink-soft">Nothing changes until a second custodian approves it.</p>
    </FormDrawer>
  )
}

function MinorsSection({ ownId }: Readonly<{ ownId: string }>) {
  const policies = useChannelPolicies()
  const { form, decidePolicy } = useCaseSteps('change how minors take part')
  const [isProposing, setIsProposing] = useState(false)
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold text-ink">People under eighteen</h2>
        <Button size="sm" onClick={() => setIsProposing(true)}>
          Propose a change
        </Button>
      </div>
      <ErrorNote message={form.error} />
      <Loaded query={policies} what="The rules for minors">
        {(items) => (
          <div className="space-y-3">
            {!items.some((item) => item.status === 'active') && <p className="text-sm text-ink">They take part {MINOR_POLICIES.guardian_only.toLowerCase()}.</p>}
            {items.length > 0 && (
              <ul className="divide-y divide-line rounded-xl border border-line bg-surface">
                {items.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm text-ink">
                    <div>
                      <p className="font-medium">{MINOR_POLICIES[item.choice]}</p>
                      <p className="text-xs text-ink-soft">
                        {policyStatus(item)}, proposed <When at={item.created_at} />. Assessment: {item.assessment}
                      </p>
                    </div>
                    {item.status === 'proposed' && item.proposed_by_id !== ownId && (
                      <div className="flex gap-2">
                        <Button size="sm" variant="primary" disabled={form.busy} onClick={() => decidePolicy(item.id, true)}>
                          Approve
                        </Button>
                        <Button size="sm" disabled={form.busy} onClick={() => decidePolicy(item.id, false)}>
                          Reject
                        </Button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </Loaded>
      {isProposing && <ProposePolicyDrawer onClose={() => setIsProposing(false)} />}
      {form.modal}
    </section>
  )
}

export function ChatReportsPage() {
  const { accountId } = useSignedInUser()
  const [status, setStatus] = useState<ReportStatus | ''>('')
  const { list, rows } = useReports(status || null)
  const { form, read } = useCaseSteps('open this report')
  const [opened, setOpened] = useState<Report | null>(null)
  const columns: Column<ReportSummary>[] = [
    { header: 'Received', accessor: (row) => <When at={row.created_at} /> },
    { header: 'Kind', accessor: (row) => (row.kind === 'message' ? 'A message' : 'A concern') },
    { header: 'Status', accessor: (row) => <StatusPill label={REPORT_STATUSES[row.status]} /> },
    {
      header: 'Open',
      accessor: (row) => (
        <Button size="sm" disabled={form.busy} aria-label={`Open the report received ${formatDateTime(row.created_at)}`} onClick={() => read(row.id, setOpened)}>
          Open
        </Button>
      ),
    },
  ]
  return (
    <div className="space-y-8">
      <PageHeading title="Reported conversations">Opening a report is recorded. You never see a report about yourself.</PageHeading>
      <section className="space-y-3">
        <div className="max-w-60">
          <Field label="Status">
            <Select value={status} onChange={(value) => setStatus(value as ReportStatus | '')}>
              <option value="">All</option>
              {STATUSES.map((one) => (
                <option key={one} value={one}>
                  {REPORT_STATUSES[one]}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <ErrorNote message={form.error} />
        <Loaded query={list} what="The reports">
          {() => (
            <>
              <Table columns={columns} rows={rows} rowKey={(row) => row.id} emptyMessage="Nothing has been reported." />
              <LoadMore list={list} what="reports" />
            </>
          )}
        </Loaded>
      </section>
      <MinorsSection ownId={accountId} />
      {opened && <ReportPanel key={opened.id} opened={opened} ownId={accountId} onClose={() => setOpened(null)} />}
      {form.modal}
    </div>
  )
}
