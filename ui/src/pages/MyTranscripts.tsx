import { useState, type SubmitEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Table, type Column } from '@/components/ui/Table'
import { SidePanel } from '@/components/ui/SidePanel'
import { usePagedRows } from '@/components/ui/usePagedRows'
import { inputClass, labelClass } from '@/lib/formStyles'
import { formatDate, todayIso } from '@/lib/dates'
import { UserFacingError } from '@/lib/errors'
import {
  formatFileSize,
  maxInstitution,
  transcriptAccept,
  transcriptGraduates,
  transcriptPeriods,
  transcriptProblem,
  transcriptsFor,
  transcriptStatusLabel,
  uploadTranscript,
  type PortalTranscript,
  type TranscriptFile,
  type TranscriptInput,
} from '@/lib/transcripts'
import { Button } from '@/components/ui/Button'
import { Select } from '@/components/ui/Select'

const failure = (err: unknown) => (err instanceof UserFacingError ? err.message : 'Your transcript could not be uploaded. Try again.')

function UploadPanel({ graduateId, onClose }: { graduateId: string; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [years] = useState(() => {
    const now = Number(todayIso().slice(0, 4))
    return Array.from({ length: now - 1999 }, (_, i) => now - i)
  })
  const [institution, setInstitution] = useState('')
  const [year, setYear] = useState(String(years[0]))
  const [period, setPeriod] = useState('')
  const [file, setFile] = useState<TranscriptFile | null>(null)
  const [error, setError] = useState<string | null>(null)
  const input: TranscriptInput = { institution, year: Number(year), period, file }
  const send = useMutation({
    mutationFn: (value: TranscriptInput) => Promise.resolve(uploadTranscript(graduateId, value)),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['transcripts'] })
      onClose()
    },
    onError: (err) => setError(failure(err)),
  })
  const submit = (e: SubmitEvent<HTMLFormElement>) => {
    e.preventDefault()
    const problem = transcriptProblem(graduateId, input)
    setError(problem)
    if (!problem) send.mutate(input)
  }

  return (
    <SidePanel
      open
      onClose={onClose}
      title="Upload a transcript"
      subtitle="PDF, JPEG or PNG, up to 10 MB"
      footer={
        <>
          <Button type="button" onClick={onClose}>
            Close
          </Button>
          <Button type="submit" form="transcript-form" variant="primary" disabled={send.isPending}>
            Upload
          </Button>
        </>
      }
    >
      <form id="transcript-form" noValidate onSubmit={submit} className="space-y-4">
        {error && (
          <p role="alert" className="rounded-lg bg-danger/10 px-3 py-2 text-sm text-danger">
            {error}
          </p>
        )}
        <label className="block space-y-1.5">
          <span className={labelClass}>School or college</span>
          <input className={inputClass} value={institution} maxLength={maxInstitution} onChange={(e) => setInstitution(e.target.value)} autoFocus />
        </label>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block space-y-1.5">
            <span className={labelClass}>Year</span>
            <Select value={year} onChange={(v) => setYear(v)}>
              {years.map((y) => (
                <option key={y} value={y}>
                  {y}
                </option>
              ))}
            </Select>
          </label>
          <label className="block space-y-1.5">
            <span className={labelClass}>Term or semester</span>
            <Select value={period} onChange={(v) => setPeriod(v)}>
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
              const chosen = e.target.files?.[0]
              setFile(chosen ? { name: chosen.name, size: chosen.size, type: chosen.type } : null)
            }}
          />
        </label>
        {file && (
          <p className="text-sm text-ink-soft">
            {file.name}, {formatFileSize(file.size)}
          </p>
        )}
      </form>
    </SidePanel>
  )
}

export function MyTranscripts() {
  const [graduates] = useState(transcriptGraduates)
  const [graduateId, setGraduateId] = useState(() => graduates[0]?.id ?? '')
  const [uploading, setUploading] = useState(false)
  const { data = [], isPending, isError } = useQuery({ queryKey: ['transcripts', graduateId], queryFn: () => transcriptsFor(graduateId) })

  const columns: Column<PortalTranscript>[] = [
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
  const paged = usePagedRows(data, 'transcripts', columns)

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-ink">My transcripts</h1>
          <p className="text-sm text-ink-soft">
            Upload your transcript after each term or semester. KenyaHELP checks it and tells you here if anything is missing.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="block space-y-1.5">
            <span className={labelClass}>Preview the portal as</span>
            <Select
              value={graduateId}
              onChange={(v) => {
                setGraduateId(v)
                setUploading(false)
                paged.firstPage()
              }}
            >
              {graduates.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </Select>
          </label>
          <Button type="button" variant="primary" onClick={() => setUploading(true)} disabled={!graduateId}>
            Upload a transcript
          </Button>
        </div>
      </div>
      {isError ? (
        <p className="text-sm text-danger">Your transcripts could not be loaded. Try again shortly.</p>
      ) : (
        <div className="space-y-4">
          <Table columns={columns} rows={paged.rows} {...paged.sortProps} rowKey={(t) => t.id} loading={isPending} emptyMessage="You have not uploaded any transcripts yet." />
          {paged.pagination}
        </div>
      )}
      {uploading && <UploadPanel key={graduateId} graduateId={graduateId} onClose={() => setUploading(false)} />}
    </div>
  )
}
