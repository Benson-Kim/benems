import { Download } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import type { Campaign, QuestionResult, ResultCell } from '../api/types'
import { useResults } from '../hooks/queries'
import { useSurveysAccess } from '../hooks/useSurveysAccess'
import { useCampaignMutations } from '../hooks/useSurveysWrite'
import { CAMPAIGN_WORDS, failureOf } from '../model/errors'
import { ErrorNote, LoadFailure, Panel } from './parts'

export function ResultsPanel({ campaign }: Readonly<{ campaign: Campaign }>) {
  // Figures that change with each answer would show what the last person said, so the server holds them until the end.
  const isEarly = campaign.mode === 'anonymous' && campaign.status !== 'closed'
  const { canDownload } = useSurveysAccess()
  const { data: loaded, error, isFetching, refetch } = useResults(campaign.id, !isEarly)
  const data = isEarly ? undefined : loaded
  const { form, download } = useCampaignMutations()
  return (
    <Panel
      title="Results"
      actions={
        data &&
        canDownload && (
          <Button size="sm" disabled={form.busy} onClick={() => download(campaign)}>
            <Download className="size-3.5" aria-hidden="true" />
            {form.busy ? 'Preparing…' : 'Download as CSV'}
          </Button>
        )
      }
    >
      <ErrorNote message={form.error} />
      {isEarly && <p className="text-sm text-ink-soft">Results of an anonymous campaign are given out once it has closed.</p>}
      {error && <Refusal error={error} retry={refetch} busy={isFetching} />}
      {!isEarly && !data && !error && <p className="text-sm text-ink-soft">Loading…</p>}
      {data && (
        <div className="space-y-6">
          {campaign.mode === 'anonymous' && (
            <p className="text-xs text-ink-soft">“Hidden” stands for a figure that could tell what fewer than {data.min_k_anonymity} people answered, or what everybody did.</p>
          )}
          {data.questions.map((question) => (
            <Figures key={question.question_id} question={question} />
          ))}
        </div>
      )}
      {form.modal}
    </Panel>
  )
}

function Refusal({ error, retry, busy }: Readonly<{ error: unknown; retry: () => unknown; busy: boolean }>) {
  const failure = failureOf(error, 'The results could not be loaded. Try again shortly.', CAMPAIGN_WORDS)
  return failure.kind === 'rule' ? <p className="text-sm text-ink-soft">{failure.message}</p> : <LoadFailure message={failure.message} retry={retry} busy={busy} />
}

const shown = (figure: number | string | null) => (figure === null ? 'Hidden' : String(figure))

const WITH_AVERAGE = ['likert_scale', 'numeric']

function Figures({ question }: Readonly<{ question: QuestionResult }>) {
  const rows = [...new Set(question.cells.map(({ row_id }) => row_id))]
  const most = Math.max(1, ...question.cells.map(({ count }) => count ?? 0))
  return (
    <section className="space-y-2">
      <h3 className="text-sm font-semibold wrap-break-word text-ink">{question.label}</h3>
      <p className="text-xs text-ink-soft">
        {`Answered: ${shown(question.answered)}`}
        {WITH_AVERAGE.includes(question.kind) && question.answered !== 0 && `, average ${shown(question.mean)}`}
      </p>
      {rows.map((row) => {
        const cells = question.cells.filter(({ row_id }) => row_id === row)
        return (
          <div key={row} className="space-y-1.5">
            {cells[0].row_label && <p className="text-xs font-medium text-ink">{cells[0].row_label}</p>}
            {cells.map((cell) => (
              <Bar key={cell.option_id} cell={cell} most={most} />
            ))}
          </div>
        )
      })}
    </section>
  )
}

function Bar({ cell: { label, count }, most }: Readonly<{ cell: ResultCell; most: number }>) {
  return (
    <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)_3.5rem] items-center gap-3 text-xs text-ink">
      <span className="wrap-break-word">{label}</span>
      <span className="h-2 rounded-full bg-surface-muted" aria-hidden="true">
        {count !== null && count > 0 && <span className="block h-2 rounded-full bg-action" style={{ width: `${(count / most) * 100}%` }} />}
      </span>
      <span className={`text-right tabular-nums ${count === null ? 'text-ink-soft' : ''}`}>{shown(count)}</span>
    </div>
  )
}
