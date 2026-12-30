import { useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ConfirmActionDialog } from '@/components/records/ConfirmActionDialog'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'
import { StatusPill } from '@/components/ui/StatusPill'
import type { Definition, Instrument, VersionSummary } from '../api/types'
import { useInstrument, useVersion } from '../hooks/queries'
import { useSurveysAccess } from '../hooks/useSurveysAccess'
import { useInstrumentMutations } from '../hooks/useSurveysWrite'
import { confirmRetire } from '../model/confirmations'
import { versionStates } from '../model/enums'
import { failureOf, isNoLongerOpen, SURVEY_WORDS } from '../model/errors'
import { shapeProblems } from '../model/logic'
import { Builder } from './Builder'
import { LogicMap } from './LogicMap'
import { BackLink, ErrorNote, LoadFailure, Panel } from './parts'
import { PreviewDrawer } from './PreviewDrawer'
import { ReadOnlyQuestions } from './ReadOnlyQuestions'
import { SurveyFormModal } from './SurveyFormModal'

export function SurveyPage() {
  const { instrumentId = '' } = useParams()
  const { data, error, isPending, isFetching, refetch } = useInstrument(instrumentId)
  const isClosed = isNoLongerOpen(error)
  return (
    <div className="animate-content-in space-y-6">
      <BackLink to="/surveys">Surveys</BackLink>
      {isPending && <p className="text-sm text-ink-soft">Loading…</p>}
      {isClosed && <ErrorNote message={SURVEY_WORDS.closed} />}
      {error && !isClosed && <LoadFailure message={failureOf(error, 'This survey could not be loaded. Try again shortly.', SURVEY_WORDS).message} retry={refetch} busy={isFetching} />}
      {data && !isClosed && <Versions key={data.id} instrument={data} />}
    </div>
  )
}

function Versions({ instrument }: Readonly<{ instrument: Instrument }>) {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const { canManage, canChange } = useSurveysAccess()
  const { form, retire } = useInstrumentMutations()
  const [asking, setAsking] = useState<VersionSummary | null>(null)
  const [isCopying, setIsCopying] = useState(false)
  const [isDirty, setIsDirty] = useState(false)
  const { versions } = instrument
  const shown = versions.find(({ template_version }) => String(template_version) === params.get('version')) ?? versions[0]
  if (!shown) return <p className="text-sm text-ink-soft">This survey has no version left.</p>
  const canEdit = canChange(instrument) && shown === versions[0]
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold wrap-break-word text-ink">{instrument.title}</h1>
          <p className="flex flex-wrap items-center gap-2 text-sm text-ink-soft">
            {instrument.code}
            <StatusPill {...versionStates[shown.status]} />
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="w-52">
            <Select aria-label="Version" value={shown.template_version} disabled={isDirty} onChange={(chosen) => setParams({ version: chosen }, { replace: true })}>
              {versions.map(({ id, template_version, status }) => (
                <option key={id} value={template_version}>
                  {`Version ${template_version}, ${versionStates[status].label.toLowerCase()}`}
                </option>
              ))}
            </Select>
          </div>
          {canManage && (
            <Button disabled={isDirty} onClick={() => setIsCopying(true)}>
              Make a copy
            </Button>
          )}
          {canChange(instrument) && shown.status === 'published' && (
            <Button disabled={isDirty} onClick={() => setAsking(shown)}>
              Retire
            </Button>
          )}
        </div>
      </div>
      {canManage && !canChange(instrument) && (
        <p className="text-sm text-ink-soft">This survey belongs to the whole organization. You can read it, or make a copy to change for yourself.</p>
      )}
      {/* Only the newest version leads to the next draft */}
      <VersionBody key={canEdit ? 'newest' : shown.id} instrument={instrument} version={shown} canEdit={canEdit} onDirty={setIsDirty} />
      <ConfirmActionDialog
        asking={asking && confirmRetire(asking)}
        form={form}
        onConfirm={() => asking && retire(instrument, asking.id, () => setAsking(null))}
        onClose={() => {
          setAsking(null)
          form.clear()
        }}
      />
      {form.modal}
      {isCopying && <SurveyFormModal copyOf={{ instrument, version: shown }} onClose={() => setIsCopying(false)} onSaved={({ id }) => void navigate(`/surveys/${encodeURIComponent(id)}`)} />}
    </>
  )
}

function VersionBody({ instrument, version, canEdit, onDirty }: Readonly<{ instrument: Instrument; version: VersionSummary; canEdit: boolean; onDirty: (isDirty: boolean) => void }>) {
  const { data, error, isFetching, refetch } = useVersion(instrument, version.id)
  // The builder keeps the text it started from, so a later reading never replaces what somebody is typing.
  // Starting again waits for a record newer than the one just changed, which may still be on screen for a moment.
  const [olderThan, setOlderThan] = useState(0)
  const [started, setStarted] = useState<{ instrument: Instrument; definition: Definition } | null>(null)
  const [isPreviewed, setIsPreviewed] = useState(false)
  if (canEdit && data && !started && instrument.version > olderThan) setStarted({ instrument, definition: data.definition })
  if (canEdit && started) {
    return (
      <Builder
        key={started.instrument.version}
        instrument={instrument}
        definition={started.definition}
        isDraft={version.status === 'draft'}
        onDirty={onDirty}
        onReload={(changed) => {
          setOlderThan(changed)
          setStarted(null)
        }}
      />
    )
  }
  if (error) return <LoadFailure message={failureOf(error, 'This version could not be loaded. Try again shortly.', SURVEY_WORDS).message} retry={refetch} busy={isFetching} />
  if (!data || canEdit) return <p className="text-sm text-ink-soft">Loading…</p>
  return (
    <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
      <Panel
        title={`Questions (${data.definition.questions.length})`}
        actions={
          <Button size="sm" onClick={() => setIsPreviewed(true)}>
            Try it
          </Button>
        }
      >
        <ReadOnlyQuestions definition={data.definition} />
      </Panel>
      <Panel title="How questions lead to each other">
        <LogicMap definition={data.definition} problems={shapeProblems(data.definition)} />
      </Panel>
      {isPreviewed && <PreviewDrawer definition={data.definition} onClose={() => setIsPreviewed(false)} />}
    </div>
  )
}
