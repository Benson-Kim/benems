import { Link } from 'react-router-dom'
import { StatusPill } from '@/components/ui/StatusPill'
import { formatDate } from '@/lib/dates'
import { NotFoundError } from '@/lib/storeTypes'
import type { OwnSurveySummary } from '../api/types'
import { useOwnSurveys } from '../hooks/queries'
import { modeLabels } from '../model/enums'
import { failureOf, SURVEY_WORDS } from '../model/errors'
import { LoadFailure, LoadMore } from './parts'

function OwnStatus({ survey }: Readonly<{ survey: OwnSurveySummary }>) {
  if (survey.status === 'completed') return <StatusPill label={survey.completed_on ? `Sent ${formatDate(survey.completed_on)}` : 'Sent'} tone="bg-success/10 text-success" />
  return survey.takes_answers ? <StatusPill label="Waiting for your answers" tone="bg-warning/10 text-warning" /> : <StatusPill label="Closed" />
}

export function OwnSurveysPage() {
  const { list, rows } = useOwnSurveys()
  return (
    <div className="animate-content-in max-w-3xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">My surveys</h1>
        <p className="text-sm text-ink-soft">Surveys sent to you. You can stop part way and carry on later.</p>
      </div>
      {list.isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {list.isError && !list.isFetchNextPageError && (
        <LoadFailure
          message={list.error instanceof NotFoundError ? 'Your account is not linked to a graduate record, so no surveys can be sent to it.' : failureOf(list.error, 'Your surveys could not be loaded. Try again shortly.', SURVEY_WORDS).message}
          retry={list.refetch}
          busy={list.isFetching}
        />
      )}
      {list.isSuccess && !rows.length && <p className="text-sm text-ink-soft">No surveys have been sent to you.</p>}
      <ul className="space-y-3">
        {rows.map((survey) => (
          <li key={survey.id}>
            <Link to={`/my/surveys/${encodeURIComponent(survey.id)}`} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 rounded-xl border border-line bg-surface p-4 hover:border-action">
              <span className="min-w-0 space-y-0.5">
                <span className="block text-sm font-semibold wrap-break-word text-ink">{survey.title}</span>
                <span className="block text-xs text-ink-soft">
                  {modeLabels[survey.mode]}
                  {survey.takes_answers && `, open until ${formatDate(survey.closes_on)}`}
                </span>
              </span>
              <OwnStatus survey={survey} />
            </Link>
          </li>
        ))}
      </ul>
      <LoadMore list={list} what="surveys" />
    </div>
  )
}
