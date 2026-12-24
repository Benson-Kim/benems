import { useState } from 'react'
import { FileSpreadsheet, ListChecks, Check, UploadCloud, CheckCircle2 } from 'lucide-react'
import { Modal } from '@/components/ui/Modal'
import { AttachmentsDropzone } from '@/components/family/AttachmentsDropzone'
import type { ImportTarget } from '@/lib/educationTypes'
import type { UploadKind } from '@/lib/fileValidation'
import { Button } from '@/components/ui/Button'

const targets: { key: ImportTarget; label: string; desc: string; icon: typeof FileSpreadsheet }[] = [
  {
    key: 'records',
    label: 'Academic Records',
    desc: 'Bulk-add term records (year, level, term, grades, position) to the Academic History list.',
    icon: ListChecks,
  },
  {
    key: 'subjects',
    label: 'Subjects & Grades',
    desc: "Fill in a single term's subject scores from a marksheet or report card.",
    icon: FileSpreadsheet,
  },
]

const IMPORT_KINDS: readonly UploadKind[] = ['xlsx', 'csv', 'text', 'pdf']

interface Props {
  open: boolean
  onClose: () => void
  onImport: (data: { target: ImportTarget; file: File }) => void
}

export function ImportDataModal({ open, onClose, onImport }: Readonly<Props>) {
  const [step, setStep] = useState<1 | 2 | 3>(1)
  const [target, setTarget] = useState<ImportTarget | null>(null)
  const [file, setFile] = useState<File | null>(null)

  const [prevOpen, setPrevOpen] = useState(open)
  if (open !== prevOpen) {
    setPrevOpen(open)
    if (open) {
      setStep(1)
      setTarget(null)
      setFile(null)
    }
  }

  return (
    <Modal open={open} onClose={onClose} title="Import Data" size="lg" footer={null}>
      {step === 1 && (
        <div className="space-y-5">
          <p className="text-sm text-ink-soft">What would you like to import for this student?</p>
          <div className="space-y-2.5">
            {targets.map((t) => {
              const selected = target === t.key
              return (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => {
                    if (t.key !== target) {
                      setTarget(t.key)
                      setFile(null)
                    }
                  }}
                  className={`relative flex w-full items-center gap-4 rounded-xl border px-4 py-3.5 text-left transition-colors ${
                    selected ? 'border-action bg-action/5' : 'border-line hover:bg-surface-muted'
                  }`}
                >
                  <span
                    className={`flex size-11 shrink-0 items-center justify-center rounded-lg ${
                      selected ? 'bg-action text-white' : 'bg-action/10 text-action'
                    }`}
                  >
                    <t.icon className="size-5" />
                  </span>
                  <div className="min-w-0">
                    <p className="text-sm font-semibold text-ink">{t.label}</p>
                    <p className="text-xs text-ink-soft">{t.desc}</p>
                  </div>
                  {selected && (
                    <span className="absolute right-4 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center rounded-full bg-action text-white">
                      <Check className="size-3.5" />
                    </span>
                  )}
                </button>
              )
            })}
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button type="button" variant="secondary" onClick={onClose}>Cancel</Button>
            <Button type="button" variant="primary" disabled={!target} onClick={() => setStep(2)}>
              Continue
            </Button>
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="space-y-5">
          <p className="text-sm text-ink-soft">
            Upload a spreadsheet, CSV, text file, or PDF containing the{' '}
            {target === 'records' ? 'academic records' : 'subject scores'} you want to import.
          </p>
          <AttachmentsDropzone
            file={file}
            onFileSelect={setFile}
            kinds={IMPORT_KINDS}
            hint="Accepted formats: XLSX, CSV, TXT, PDF  |  Maximum file size: 10MB"
          />

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button type="button" variant="secondary" onClick={() => setStep(1)}>Back</Button>
            <Button type="button" variant="primary" disabled={!file} onClick={() => setStep(3)}>
              Continue
            </Button>
          </div>
        </div>
      )}

      {step === 3 && file && target && (
        <div className="space-y-5">
          <div className="flex items-start gap-3 rounded-lg border border-success/20 bg-success/5 px-4 py-3.5">
            <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" />
            <div className="text-sm">
              <p className="font-medium text-ink">File ready to import</p>
              <p className="mt-0.5 text-ink-soft">
                We'll read <span className="font-medium text-ink">{file.name}</span> and add the{' '}
                {target === 'records' ? 'academic records' : 'subject scores'} found inside to this student's
                profile. Review the details below before confirming.
              </p>
            </div>
          </div>

          <div className="rounded-lg border border-line p-4">
            <div className="flex items-center justify-between text-sm">
              <span className="text-ink-soft">Importing into</span>
              <span className="font-medium text-ink">
                {target === 'records' ? 'Academic Records' : 'Subjects & Grades'}
              </span>
            </div>
            <div className="mt-2.5 flex items-center justify-between text-sm">
              <span className="text-ink-soft">File</span>
              <span className="font-medium text-ink">{file.name}</span>
            </div>
            <div className="mt-2.5 flex items-center justify-between text-sm">
              <span className="text-ink-soft">File size</span>
              <span className="font-medium text-ink">{file.size < 1024 ? `${file.size} B` : `${(file.size / 1024).toFixed(0)} KB`}</span>
            </div>
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <Button type="button" variant="secondary" onClick={() => setStep(2)}>Back</Button>
            <Button
              type="button"
              variant="primary"
              onClick={() => {
                onImport({ target, file })
              }}
            >
              <span className="flex items-center gap-2">
                <UploadCloud className="size-4" /> Confirm Import
              </span>
            </Button>
          </div>
        </div>
      )}
    </Modal>
  )
}
