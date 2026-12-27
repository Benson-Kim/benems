import { useParams } from 'react-router-dom'
import type { OwnSurvey } from '../api/types'
import { useOwnSurvey } from '../hooks/queries'
import { failureOf, SURVEY_WORDS } from '../model/errors'
import { BackLink, LoadFailure } from './parts'
import { SurveyRunner } from './SurveyRunner'

function Body({ survey }: Readonly<{ survey: OwnSurvey }>) {
  if (survey.status === 'completed') return <p className="text-sm text-ink">Thank you. Your answers have been sent, and nothing more is needed from you.</p>
  if (survey.status === 'withdrawn' || !survey.takes_answers) return <p className="text-sm text-ink">This survey has closed, so it takes no more answers.</p>
  return <SurveyRunner key={survey.id} survey={survey} />
}

export function OwnSurveyPage() {
  const { surveyId = '' } = useParams()
  const { data, error, isPending, isFetching, refetch } = useOwnSurvey(surveyId)
  return (
    <div className="animate-content-in space-y-6">
      <BackLink to="/my/surveys">My surveys</BackLink>
      {isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {error && <LoadFailure message={failureOf(error, 'This survey could not be loaded. Try again shortly.', SURVEY_WORDS).message} retry={refetch} busy={isFetching} />}
      {data && (
        <>
          <h1 className="text-2xl font-bold wrap-break-word text-ink">{data.title}</h1>
          <Body survey={data} />
        </>
      )}
    </div>
  )
}
