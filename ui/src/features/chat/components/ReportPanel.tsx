import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Loaded } from '@/components/records/Loaded'
import { ErrorNote, Field, TextField } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { SidePanel } from '@/components/ui/SidePanel'
import { StatusPill } from '@/components/ui/StatusPill'
import { TextArea } from '@/components/ui/TextArea'
import { Checkbox } from '@/components/ui/Toggles'
import type { Referral, Report } from '../api/types'
import { useReferrals } from '../hooks/queries'
import { useCaseSteps } from '../hooks/useCaseSteps'
import { referralStatus, REPORT_STATUSES, VERDICTS } from '../model/words'
import { When } from './parts'

const MAX_OUTCOME = 4000
const MAX_RECIPIENT = 200

function Referrals({ report, ownId }: Readonly<{ report: Report; ownId: string }>) {
  const { form, refer, decideReferral, collect } = useCaseSteps('hand this report to an authority')
  const referrals = useReferrals(report.id)
  const [recipient, setRecipient] = useState('')
  const [takesUnscanned, setTakesUnscanned] = useState(false)
  const isWaiting = report.files.some((file) => file.verdict === 'pending_av_scan')
  const [collecting, setCollecting] = useState<Referral | null>(null)
  return (
    <section className="space-y-3">
      <h3 className="text-sm font-semibold text-ink">Referrals</h3>
      <p className="text-xs text-ink-soft">Two custodians who did not appoint each other have to agree before a signed archive is prepared.</p>
      <Loaded query={referrals} what="The referrals">
        {(items) => (
          <ul className="space-y-2">
            {items.map((item) => (
              <li key={item.id} className="space-y-2 rounded-lg border border-line p-3 text-sm text-ink">
                <p className="font-medium">{item.recipient}</p>
                <p className="text-xs text-ink-soft">
                  {referralStatus(item)}, proposed <When at={item.created_at} />
                  {item.proposed_by_id === ownId && ' by you'}
                  {item.takes_unscanned_files && ', with files nobody has checked for viruses'}
                </p>
                {item.status === 'proposed' && item.proposed_by_id !== ownId && (
                  <div className="flex gap-2">
                    <Button size="sm" variant="primary" disabled={form.busy} onClick={() => decideReferral(item.id, true)}>
                      Approve
                    </Button>
                    <Button size="sm" disabled={form.busy} onClick={() => decideReferral(item.id, false)}>
                      Reject
                    </Button>
                  </div>
                )}
                {item.status === 'ready' && (
                  <Button size="sm" variant="primary" disabled={form.busy} onClick={() => setCollecting(item)}>
                    Collect the archive
                  </Button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Loaded>
      <div className="flex items-end gap-2">
        <div className="grow">
          <TextField label="Propose a referral to" value={recipient} maxLength={MAX_RECIPIENT} placeholder="Name of the authority" disabled={form.busy} onChange={setRecipient} />
        </div>
        <Button disabled={form.busy || !recipient.trim()} onClick={() => refer(report.id, recipient.trim(), isWaiting && takesUnscanned, () => setRecipient(''))}>
          Propose
        </Button>
      </div>
      {isWaiting && (
        <div className="space-y-1">
          <Checkbox label="Do not wait for files to be checked for viruses" checked={takesUnscanned} disabled={form.busy} onChange={(e) => setTakesUnscanned(e.target.checked)} />
          <p className="text-xs text-ink-soft">The archive then keeps unchecked files apart and says so. Left off, the referral waits until each file is checked.</p>
        </div>
      )}
      {!collecting && <ErrorNote message={form.error} />}
      <ConfirmActionDialog
        asking={
          collecting && {
            title: 'Collect the archive now?',
            consequence: 'It can be collected only once. Have a safe place ready to store it.',
            confirm: 'Collect',
            permanent: true,
          }
        }
        form={form}
        onConfirm={() => {
          if (collecting) collect(collecting.id)
          setCollecting(null)
        }}
        onClose={() => setCollecting(null)}
      />
      {form.modal}
    </section>
  )
}

function Facts({ report }: Readonly<{ report: Report }>) {
  const facts = [
    ['Reported by', report.reporter_name || 'Unknown'],
    ['About', report.reported_name || 'Nobody named'],
    ['Received', <When key="when" at={report.created_at} />],
    ['Proof', report.message_was_proven ? 'The message is exactly what was sent' : 'In the reporter’s own words, with no message attached'],
  ] as const
  return (
    <dl className="grid grid-cols-[8rem_minmax(0,1fr)] gap-y-2 text-sm">
      {facts.map(([name, value]) => (
        <div key={name} className="contents">
          <dt className="text-ink-soft">{name}</dt>
          <dd className="wrap-break-word text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

export function ReportPanel({ opened, ownId, onClose }: Readonly<{ opened: Report; ownId: string; onClose: () => void }>) {
  const { form, move, saveFile } = useCaseSteps('handle this report')
  const [report, setReport] = useState(opened)
  const [outcome, setOutcome] = useState('')
  const isOwn = report.reporter_id === ownId
  return (
    <SidePanel open onClose={onClose} title="Reported conversation" width="max-w-lg" footer={<Button onClick={onClose}>Close</Button>}>
      <div className="space-y-6">
        <StatusPill label={REPORT_STATUSES[report.status]} />
        <Facts report={report} />
        {report.text && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">Message</h3>
            <blockquote className="wrap-break-word whitespace-pre-wrap rounded-lg bg-surface-muted p-3 text-sm text-ink">{report.text}</blockquote>
          </section>
        )}
        {report.notes && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">What the reporter wrote</h3>
            <p className="wrap-break-word whitespace-pre-wrap text-sm text-ink">{report.notes}</p>
          </section>
        )}
        {report.files.length > 0 && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">Files</h3>
            <ul className="space-y-2">
              {report.files.map((file, at) => (
                <li key={file.id} className="flex items-center justify-between gap-3 text-sm text-ink">
                  <span>
                    File {at + 1}: {VERDICTS[file.verdict]}
                  </span>
                  {file.verdict === 'clean' && (
                    <Button size="sm" disabled={form.busy} onClick={() => saveFile(report.id, file.id)}>
                      Save
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}
        {report.outcome && (
          <section className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">Outcome</h3>
            <p className="wrap-break-word whitespace-pre-wrap text-sm text-ink">{report.outcome}</p>
          </section>
        )}
        <ErrorNote message={form.error} />
        {isOwn && <p className="text-sm text-ink-soft">Someone else has to handle a report you made.</p>}
        {!isOwn && report.status === 'open' && (
          <Button variant="primary" disabled={form.busy} onClick={() => move(report.id, 'under_review', '', setReport)}>
            Take into review
          </Button>
        )}
        {!isOwn && report.status === 'under_review' && (
          <div className="space-y-2">
            <Field label="What was decided">
              <TextArea rows={4} maxLength={MAX_OUTCOME} value={outcome} disabled={form.busy} onChange={(e) => setOutcome(e.target.value)} />
            </Field>
            <Button variant="primary" disabled={form.busy || !outcome.trim()} onClick={() => move(report.id, 'closed', outcome.trim(), setReport)}>
              Close the report
            </Button>
            <p className="text-xs text-ink-soft">What is held as evidence stays held.</p>
          </div>
        )}
        <Referrals report={report} ownId={ownId} />
      </div>
      {form.modal}
    </SidePanel>
  )
}
