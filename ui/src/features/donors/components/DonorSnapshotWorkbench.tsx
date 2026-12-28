import { useState } from 'react'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Card, SectionHeading } from '@/components/records/layout'
import { Loaded } from '@/components/records/Loaded'
import { ErrorNote, Field, LoadMore } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDateTime } from '@/lib/dates'
import { can } from '@/lib/permissions'
import type { Confirmation } from '@/lib/records/types'
import { useSignedInUser } from '@/lib/session'
import type { FundedProgramme, Snapshot } from '../api/types'
import { useFundedProgrammes, useSnapshots } from '../hooks/queries'
import { useSnapshotMutations } from '../hooks/useDonorMutations'
import { snapshotBadge } from '../model/words'
import { FigureTables, HiddenFiguresNote } from './FigureTables'

type Decision = 'publish' | 'discard'

const QUESTIONS: Record<Decision, Confirmation> = {
  publish: {
    title: 'Publish these figures to the donor?',
    consequence: 'The donor can read them straight away. They cannot be changed or taken back afterwards.',
    confirm: 'Publish',
    permanent: true,
  },
  discard: {
    title: 'Discard this draft?',
    consequence: 'It cannot be published afterwards. Later figures are still compared with it, so some of them may be hidden.',
    confirm: 'Discard draft',
    permanent: true,
  },
}

function Prepare({ donorId, programmes }: Readonly<{ donorId: string; programmes: readonly FundedProgramme[] }>) {
  const { form, prepare } = useSnapshotMutations(donorId)
  const [picked, setPicked] = useState('')
  const chosen = programmes.find(({ id }) => id === picked) ?? programmes[0]
  if (!chosen) return <p className="text-sm text-ink-soft">Add what the donor supports first. Figures are counted for one programme at a time.</p>
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <div className="min-w-60">
          <Field label="Programme">
            <Select value={chosen.id} disabled={form.busy} onChange={setPicked}>
              {programmes.map((one) => (
                <option key={one.id} value={one.id}>
                  {one.programme_public_title}
                </option>
              ))}
            </Select>
          </Field>
        </div>
        <Button variant="primary" disabled={form.busy} onClick={() => prepare(chosen.id)}>
          {form.busy ? 'Preparing…' : 'Prepare a draft'}
        </Button>
      </div>
      <p className="text-xs text-ink-soft">Every draft counts for good, also a discarded one: whoever prepared it has read it. Prepare one only when you need it.</p>
      <ErrorNote message={form.error} />
      {form.modal}
    </div>
  )
}

function SnapshotCard({ donorId, snapshot }: Readonly<{ donorId: string; snapshot: Snapshot }>) {
  const user = useSignedInUser()
  const { form, decide } = useSnapshotMutations(donorId)
  const [asking, setAsking] = useState<Decision | null>(null)
  const isDraft = snapshot.status === 'draft'
  const isOwn = snapshot.prepared_by_id === user.accountId
  const close = () => {
    form.clear()
    setAsking(null)
  }
  return (
    <Card>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <StatusPill {...snapshotBadge[snapshot.status]} />
        {isDraft && snapshot.expires_at && <p className="text-xs text-ink-soft">Publish before {formatDateTime(snapshot.expires_at)}</p>}
      </div>
      <FigureTables set={snapshot.figures} />
      {isDraft && (
        <div className="flex flex-wrap items-center gap-2">
          {can(user, 'donor.publishFigures') && !isOwn && (
            <Button size="sm" variant="primary" onClick={() => setAsking('publish')}>
              Publish
            </Button>
          )}
          {can(user, 'donor.prepareFigures') && (
            <Button size="sm" onClick={() => setAsking('discard')}>
              Discard
            </Button>
          )}
          {isOwn && <p className="text-xs text-ink-soft">Someone else has to publish the figures you prepared.</p>}
        </div>
      )}
      <ConfirmActionDialog asking={asking && QUESTIONS[asking]} form={form} onConfirm={() => asking && decide(snapshot.id, asking, close)} onClose={close} />
      {form.modal}
    </Card>
  )
}

/** Staff prepare figures for one donor here, and a second person publishes them. */
export function DonorSnapshotWorkbench({ donorId, isOpen }: Readonly<{ donorId: string; isOpen: boolean }>) {
  const user = useSignedInUser()
  const programmes = useFundedProgrammes(donorId)
  const { list, rows } = useSnapshots(donorId)
  return (
    <section className="space-y-4">
      <SectionHeading title="Figures for this donor" />
      {isOpen && can(user, 'donor.prepareFigures') && (
        <Loaded query={programmes} what="What the donor supports">
          {(items) => <Prepare donorId={donorId} programmes={items} />}
        </Loaded>
      )}
      <Loaded query={list} what="The figures">
        {(data) => (
          <>
            <HiddenFiguresNote smallestGroup={data.pages[0].smallest_group} />
            {rows.length === 0 && <p className="text-sm text-ink-soft">No figures have been prepared yet.</p>}
            {rows.map((one) => (
              <SnapshotCard key={one.id} donorId={donorId} snapshot={one} />
            ))}
            <LoadMore list={list} what="figures" />
          </>
        )}
      </Loaded>
    </section>
  )
}
