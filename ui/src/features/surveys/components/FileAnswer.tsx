import { useEffect, useId, useRef } from 'react'
import { X } from 'lucide-react'
import { Button, IconButton } from '@/components/ui/Button'
import { acceptFor } from '@/lib/fileValidation'
import { labelClass } from '@/lib/formStyles'
import { DOCUMENT_KINDS, fileProblem, fileStepWords } from '@/lib/records/files'
import type { EvidenceReference } from '../api/types'
import { useOwnFiles } from '../hooks/queries'
import { useFileAnswer } from '../hooks/useFileAnswer'
import { ErrorNote } from './parts'

interface Props {
  surveyId: string
  question: EvidenceReference
  chosen: string[]
  disabled: boolean
  onChange: (update: (chosen: string[]) => string[]) => void
  /** Told when a file is being added. Gives back what to call when that is over. */
  expectFile: () => () => void
}

export function FileAnswer({ surveyId, question, chosen, disabled, onChange, expectFile }: Readonly<Props>) {
  const inputId = useId()
  const { data: files = [] } = useOwnFiles(surveyId, chosen.length > 0)
  const { add, stop, step, error } = useFileAnswer(surveyId, (id) => onChange((current) => [...current, id]))
  const isAdding = step !== null
  useEffect(() => (isAdding ? expectFile() : undefined), [isAdding, expectFile])
  const input = useRef<HTMLInputElement>(null)
  const isStopped = useRef(false)
  // The button just pressed is gone by now, and the field takes the focus again
  useEffect(() => {
    if (!isAdding && isStopped.current) input.current?.focus({ preventScroll: true })
    isStopped.current = false
  }, [isAdding])
  return (
    <div className="space-y-3">
      {chosen.length > 0 && (
        <ul className="space-y-2">
          {chosen.map((id) => {
            const file = files.find((one) => one.id === id)
            const problem = file && fileProblem(file)
            return (
              <li key={id} className="flex items-center justify-between gap-3 rounded-lg bg-surface-muted px-3 py-2 text-sm text-ink">
                <span className="min-w-0 wrap-break-word">
                  {file?.file_name ?? 'File'}
                  {problem && <span className="block text-xs text-danger">{problem}</span>}
                </span>
                <IconButton aria-label={`Remove ${file?.file_name ?? 'this file'}`} disabled={disabled} onClick={() => onChange((current) => current.filter((one) => one !== id))}>
                  <X className="size-4" aria-hidden="true" />
                </IconButton>
              </li>
            )
          })}
        </ul>
      )}
      {chosen.length < question.max_files && (
        <div className="space-y-1.5">
          <label htmlFor={inputId} className={labelClass}>
            PDF or picture, up to 20 MB. Up to {question.max_files} {question.max_files === 1 ? 'file' : 'files'}.
          </label>
          <input
            ref={input}
            id={inputId}
            type="file"
            accept={acceptFor(DOCUMENT_KINDS)}
            disabled={disabled || isAdding}
            onChange={(e) => {
              const file = e.target.files?.[0]
              e.target.value = ''
              if (file) void add(file)
            }}
            className="block w-full text-sm text-ink file:mr-3 file:h-11 file:rounded-lg file:border file:border-line file:bg-surface file:px-4 file:text-sm file:font-semibold file:text-ink sm:file:h-9"
          />
        </div>
      )}
      {step && (
        <div className="flex flex-wrap items-center gap-3">
          <p role="status" className="text-sm text-ink-soft">
            {fileStepWords[step]}
          </p>
          <Button
            size="sm"
            onClick={() => {
              isStopped.current = true
              stop()
            }}
          >
            Stop adding this file
          </Button>
        </div>
      )}
      <ErrorNote message={error} />
    </div>
  )
}
