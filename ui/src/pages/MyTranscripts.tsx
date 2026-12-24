import { useId, useMemo, useRef, useState, type SubmitEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Table, type Column } from '@/components/ui/Table'
import { SidePanel } from '@/components/ui/SidePanel'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { PreviewAs } from '@/components/portal/PreviewAs'
import { inputClass, labelClass } from '@/lib/formStyles'
import { formatDate, localTodayIso } from '@/lib/dates'
import { UserFacingError, errorText } from '@/lib/errors'
import { validateUpload, type UploadKind } from '@/lib/fileValidation'
import { usePortalGraduateState } from '@/lib/portal'
import {
  fetchTranscriptsFor,
  formatFileSize,
  maxInstitution,
  transcriptAccept,
  transcriptPeriods,
  transcriptProblem,
  transcriptStatusLabel,
  transcriptUploadClosed,
  uploadTranscript,
  type PortalTranscript,
  type TranscriptFile,
  type TranscriptInput,
} from '@/lib/transcripts'
import { isServerApiMode } from '@/lib/apiMode'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'

const transcriptKinds: readonly UploadKind[] = ['pdf', 'jpeg', 'png']

const failure = (err: unknown) => errorText(err, 'Your transcript could not be uploaded. Try again.')

function UploadPanel({ graduateId, onClose }: { graduateId: string; onClose: () => void }) {
  const queryClient = useQueryClient()
  const formId = useId()
  const years = useMemo(() => {
    const now = Number(localTodayIso().slice(0, 4))
    return Array.from({ length: now - 1999 }, (_, i) => now - i)
  }, [])
  const [institution, setInstitution] = useState('')
  const [year, setYear] = useState(() => String(years[0]))
  const [period, setPeriod] = useState('')
  const [file, setFile] = useState<TranscriptFile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const inFlightRef = useRef(false)
  const chooseCount = useRef(0)
  const choose = async (field: HTMLInputElement, chosen: File | undefined) => {
    const attempt = ++chooseCount.current
    if (!chosen) {
      setFile(null)
      return
    }
    const check = await validateUpload(chosen, transcriptKinds)
    // A newer choice replaced this one while its bytes were being read
    if (attempt !== chooseCount.current) return
    if (!check.ok) {
      setFile(null)
      setError(check.reason)
      field.value = ''
      return
    }
    setFile({ name: check.file.name, size: check.file.size, type: check.file.type })
  }
  const input: TranscriptInput = { institution, year: Number(year), period, file }
  const send = useMutation({
    mutationFn: (value: TranscriptInput) => uploadTranscript(graduateId, value),
    onSuccess: async () => {
      await Promise.allSettled([
        queryClient.invalidateQueries({ queryKey: ['transcripts'] }),
        queryClient.invalidateQueries({ queryKey: ['graduates'] }),
        queryClient.invalidateQueries({ queryKey: ['graduate-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['beneficiary', graduateId, 'timeline'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
      ])
    },
    onError: (err) => {
      if (err instanceof UserFacingError) {
        void queryClient.invalidateQueries({ queryKey: ['transcripts'] })
      }
    },
    onSettled: () => {
      inFlightRef.current = false
    },
  })
  const safeClose = () => {
    if (!send.isPending && !inFlightRef.current) onClose()
  }
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    if (send.isPending || inFlightRef.current) return
    const problem = transcriptProblem(graduateId, input)
    setError(problem)
    if (problem) return
    inFlightRef.current = true
    send.mutate(input, {
      onSuccess: () => onClose(),
      onError: (err) => setError(failure(err)),
    })
  }

  return (
    <SidePanel
      open
      onClose={safeClose}
      title="Upload a transcript"
      subtitle="PDF, JPEG or PNG, up to 10 MB"
      footer={
        <>
          <Button type="button" disabled={send.isPending} onClick={safeClose}>
            Close
          </Button>
          <Button type="submit" form={formId} variant="primary" disabled={send.isPending}>
            {send.isPending ? 'Uploading…' : 'Upload'}
          </Button>
        </>
      }
    >
      <form id={formId} noValidate aria-busy={send.isPending || undefined} onSubmit={submit} className="space-y-4">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        <fieldset disabled={send.isPending} className="space-y-4 border-0 p-0">
          <label className="block space-y-1.5">
            <span className={labelClass}>School or college</span>
            <input className={inputClass} value={institution} maxLength={maxInstitution} onChange={(e) => { setError(null); setInstitution(e.target.value) }} autoFocus />
          </label>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="block space-y-1.5">
              <span className={labelClass}>Year</span>
              <Select disabled={send.isPending} value={year} onChange={(v) => { setError(null); setYear(v) }}>
                {years.map((y) => (
                  <option key={y} value={y}>
                    {y}
                  </option>
                ))}
              </Select>
            </label>
            <label className="block space-y-1.5">
              <span className={labelClass}>Term or semester</span>
              <Select disabled={send.isPending} value={period} onChange={(v) => { setError(null); setPeriod(v) }}>
                <option value="">Choose one</option>
                {transcriptPeriods.map((p) => (
                  <option key={p} value={p}>
                    {p}
                  </option>
                ))}
              </Select>
            </label>
          </div>
          <label className="block space-y-1.5">
            <span className={labelClass}>Transcript file</span>
            <input
              type="file"
              accept={transcriptAccept}
              className={inputClass}
              onChange={(e) => {
                setError(null)
                void choose(e.target, e.target.files?.[0])
              }}
            />
          </label>
          {file && (
            <p className="text-sm text-ink-soft">
              {file.name}, {formatFileSize(file.size)}
            </p>
          )}
        </fieldset>
      </form>
    </SidePanel>
  )
}

const emptyTranscripts: PortalTranscript[] = []
const transcriptColumns: Column<PortalTranscript>[] = [
  { header: 'Covers', accessor: (t) => `${t.period} ${t.year}`, sortValue: (t) => `${t.year} ${t.period}` },
  { header: 'School or college', accessor: (t) => t.institution, sortValue: (t) => t.institution },
  {
    header: 'File',
    sortValue: (t) => t.file.name,
    accessor: (t) => (
      <span className="break-all">
        {t.file.name} <span className="text-ink-soft">({formatFileSize(t.file.size)})</span>
      </span>
    ),
  },
  { header: 'Uploaded', accessor: (t) => formatDate(t.uploadedOn), sortValue: (t) => t.uploadedOn },
  {
    header: 'Status',
    sortValue: (t) => transcriptStatusLabel(t.status),
    accessor: (t) => (
      <span>
        {transcriptStatusLabel(t.status)}
        {t.returnReason && <span className="block text-ink-soft">{t.returnReason}</span>}
      </span>
    ),
  },
]

export function MyTranscripts() {
  const { graduates, graduateId, setGraduateId, emptyMessage } = usePortalGraduateState()
  const [uploading, setUploading] = useState(false)
  const [prevGraduateId, setPrevGraduateId] = useState(graduateId)
  const { data = emptyTranscripts, isLoading, isError, error, isFetching, refetch } = useQuery({
    queryKey: ['transcripts', graduateId],
    queryFn: ({ signal }) => fetchTranscriptsFor(graduateId, signal),
    enabled: Boolean(graduateId),
  })
  const paged = usePagedRows(data, 'transcripts', transcriptColumns)
  if (graduateId !== prevGraduateId) {
    setPrevGraduateId(graduateId)
    if (uploading) setUploading(false)
    paged.firstPage()
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">My transcripts</h1>
          <p className="text-sm text-ink-soft">
            {isServerApiMode
              ? transcriptUploadClosed
              : 'Upload your transcript after each term or semester. KenyaHELP checks it and tells you here if anything is missing.'}
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <PreviewAs
            graduates={graduates}
            value={graduateId}
            onChange={(id) => {
              setGraduateId(id)
              setUploading(false)
              paged.firstPage()
            }}
          />
          {!isServerApiMode && (
            <Button type="button" variant="primary" onClick={() => setUploading(true)} disabled={!graduateId}>
              Upload a transcript
            </Button>
          )}
        </div>
      </div>
      {!graduateId ? (
        <p className="text-sm text-ink-soft">{emptyMessage}</p>
      ) : isError ? (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-sm text-danger">{errorText(error, 'Your transcripts could not be loaded. Try again shortly.')}</p>
          <Button type="button" size="sm" disabled={isFetching} onClick={() => void refetch()}>
            {isFetching ? 'Trying again…' : 'Try again'}
          </Button>
        </div>
      ) : (
        <div className="space-y-4">
          <Table columns={transcriptColumns} rows={paged.rows} {...paged.sortProps} rowKey={(t) => t.id} loading={isLoading} emptyMessage="You have not uploaded any transcripts yet." />
          {paged.pagination}
        </div>
      )}
      {graduateId && uploading && <UploadPanel key={graduateId} graduateId={graduateId} onClose={() => setUploading(false)} />}
    </div>
  )
}
