import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Card, SectionHeading } from '@/components/records/layout'
import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { ErrorNote } from '@/components/records/parts'
import { Button } from '@/components/ui/Button'
import { CompartmentSwitcher } from '@/features/workspaces'
import { formatDate } from '@/lib/dates'
import { errorText } from '@/lib/errors'
import { useSubmitLock } from '@/lib/useSubmitLock'
import type { DonorOverview, DonorReport } from '../api/types'
import { useDonorOverview } from '../hooks/queries'
import { useOpenReport } from '../hooks/useDonorMutations'
import { FigureTables, HiddenFiguresNote } from './FigureTables'
import { ProgrammeTracker } from './ProgrammeTracker'

const Nothing = ({ children }: Readonly<{ children: string }>) => <p className="text-sm text-ink-soft">{children}</p>

function Reports({ reports }: Readonly<{ reports: readonly DonorReport[] }>) {
  const open = useOpenReport()
  const { run, busy } = useSubmitLock()
  const [error, setError] = useState<string | null>(null)
  const save = (id: string) => {
    setError(null)
    void run(() => open(id)).catch((err: unknown) => setError(errorText(err, 'The report could not be opened. Try again.')))
  }
  if (reports.length === 0) return <Nothing>No report has been shared with you yet.</Nothing>
  return (
    <div className="space-y-3">
      <ErrorNote message={error} />
      <ul className="space-y-2">
        {reports.map(({ id, file_name, created_at }) => (
          <li key={id} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line px-3 py-2.5">
            <span className="min-w-0">
              <span className="block wrap-break-word text-sm text-ink">{file_name}</span>
              <span className="block text-xs text-ink-soft">{formatDate(created_at)}</span>
            </span>
            <Button size="sm" disabled={busy} aria-label={`Download ${file_name}`} onClick={() => save(id)}>
              Download
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}

function SponsoredAdults({ cards }: Readonly<{ cards: DonorOverview['sponsorship_cards'] }>) {
  if (cards.length === 0) return <Nothing>Nobody has agreed to share anything with you at the moment.</Nothing>
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      {cards.map(({ id, display_first_name, programme_stage_label, approved_narrative }) => (
        <Card key={id}>
          <h3 className="wrap-break-word font-semibold text-ink">{display_first_name || 'A sponsored adult'}</h3>
          {programme_stage_label && <p className="text-xs text-ink-soft">{programme_stage_label}</p>}
          {approved_narrative && <p className="wrap-break-word whitespace-pre-line text-sm text-ink">{approved_narrative}</p>}
        </Card>
      ))}
    </div>
  )
}

function Overview({ overview }: Readonly<{ overview: DonorOverview }>) {
  const { display_name, partner_code, programmes, impact, smallest_group, reports, public_figures, allow_named_sponsorship, sponsorship_cards } = overview
  return (
    <div className="space-y-8">
      <PageHeading title={display_name}>Your reference is {partner_code}. This page shows what your support makes possible. An adult is shown by first name only after they agreed to it.</PageHeading>
      <section className="space-y-4">
        <SectionHeading title="What you support" />
        {programmes.length === 0 ? <Nothing>No programme is linked to you yet.</Nothing> : programmes.map((one) => <ProgrammeTracker key={one.id} programme={one} />)}
      </section>
      <section className="space-y-4">
        <SectionHeading title="Who it reaches" />
        <HiddenFiguresNote smallestGroup={smallest_group} />
        {impact.length === 0 ? (
          <Nothing>No figures have been published to you yet.</Nothing>
        ) : (
          impact.map((one) => (
            <Card key={one.id}>
              <FigureTables set={one} />
            </Card>
          ))
        )}
      </section>
      {allow_named_sponsorship && (
        <section className="space-y-4">
          <SectionHeading title="Adults who share their story with you" />
          <p className="text-xs text-ink-soft">Each of them agreed to this and can take it back at any time. Please do not copy or pass it on.</p>
          <SponsoredAdults cards={sponsorship_cards} />
        </section>
      )}
      <section className="space-y-4">
        <SectionHeading title="Reports for you" />
        <Reports reports={reports} />
      </section>
      {public_figures.length > 0 && (
        <section className="space-y-4">
          <SectionHeading title="Public figures" />
          {public_figures.map((one) => (
            <Card key={one.source}>
              <FigureTables set={one} />
            </Card>
          ))}
        </section>
      )}
      <section className="space-y-4">
        <SectionHeading title="Questions for us" />
        <p className="text-sm text-ink-soft">
          Staff start a conversation with you when there is something to talk about. You find it under{' '}
          <Link to="/chat" className="font-medium text-action">
            Conversations
          </Link>
          .
        </p>
        <CompartmentSwitcher emptyMessage="When a committee opens a room for you, you enter it from here." />
      </section>
    </div>
  )
}

export function DonorOverviewPage() {
  return (
    <Loaded query={useDonorOverview()} what="Your overview">
      {(overview) => <Overview overview={overview} />}
    </Loaded>
  )
}
