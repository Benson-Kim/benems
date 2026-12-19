import { useState } from 'react'
import { FileSpreadsheet, ListChecks, Check, UploadCloud, CheckCircle2 } from 'lucide-react'
import { Modal, ModalButton } from '@/components/ui/Modal'
import { AttachmentsDropzone } from '@/components/family/AttachmentsDropzone'
import type { ImportTarget } from '@/lib/educationTypes'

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

const ACCEPT = '.xlsx,.xls,.csv,.txt,.pdf'

interface Props {
  open: boolean
  onClose: () => void
  onImport: (data: { target: ImportTarget; file: File }) => void
}

export function ImportDataModal({ open, onClose, onImport }: Props) {
  const [step, setStep] = useState<1 | 2 | 3>(1)
  const [target, setTarget] = useState<ImportTarget | null>(null)
  const [file, setFile] = useState<File | null>(null)

  // Clear the wizard whenever it's dismissed, by way of either path,
  // so it always restarts at step 1 next time (no effect needed).
  const reset = () => {
    setStep(1)
    setTarget(null)
    setFile(null)
  }

  const handleClose = () => {
    reset()
    onClose()
  }

  return (
    <Modal open={open} onClose={handleClose} title="Import Data" size="lg" footer={null}>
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
                  onClick={() => setTarget(t.key)}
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
                    <p className="font-semibold text-ink">{t.label}</p>
                    <p className="text-sm text-ink-soft">{t.desc}</p>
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
            <ModalButton variant="secondary" onClick={handleClose}>Cancel</ModalButton>
            <ModalButton variant="primary" disabled={!target} onClick={() => setStep(2)}>
              Continue
            </ModalButton>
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
            onFileSelect={setFile}
            accept={ACCEPT}
            hint="Accepted formats: XLSX, CSV, TXT, PDF  |  Maximum file size: 10MB"
          />

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <ModalButton variant="secondary" onClick={() => setStep(1)}>Back</ModalButton>
            <ModalButton variant="primary" disabled={!file} onClick={() => setStep(3)}>
              Continue
            </ModalButton>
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
              <span className="font-medium text-ink">{(file.size / 1024).toFixed(0)} KB</span>
            </div>
          </div>

          <div className="flex justify-end gap-3 border-t border-line pt-5">
            <ModalButton variant="secondary" onClick={() => setStep(2)}>Back</ModalButton>
            <ModalButton
              variant="primary"
              onClick={() => {
                onImport({ target, file })
                reset()
              }}
            >
              <span className="flex items-center gap-2">
                <UploadCloud className="size-4" /> Confirm Import
              </span>
            </ModalButton>
          </div>
        </div>
      )}
    </Modal>
  )
}
