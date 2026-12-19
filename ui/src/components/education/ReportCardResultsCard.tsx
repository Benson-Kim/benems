import { FileText, Download, FileCheck } from 'lucide-react'
import type { EducationDocument } from '@/lib/educationTypes'

interface Props {
  documents: EducationDocument[]
  onViewDocument?: (doc: EducationDocument) => void
  onViewAll?: () => void
}

export function ReportCardResultsCard({ documents, onViewDocument, onViewAll }: Props) {
  const primary = documents[0]

  return (
    <div className="rounded-xl border border-line bg-surface p-5">
      <div className="mb-4 flex items-center gap-2.5">
        <span className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
          <FileCheck className="size-4" />
        </span>
        <h2 className="text-base font-semibold text-ink">Report Card / Results</h2>
      </div>

      {primary ? (
        <>
          <div className="flex items-start gap-3 rounded-lg border border-line p-3">
            <span className="flex size-10 shrink-0 items-center justify-center rounded bg-brand-red/10 text-[10px] font-bold text-brand-red">
              <FileText className="size-5" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-ink">{primary.name}</p>
              <p className="text-xs text-ink-soft">Uploaded by {primary.uploadedBy}</p>
              <p className="text-xs text-ink-soft">{primary.date} &middot; {primary.size}</p>
            </div>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2.5">
            <button
              onClick={() => onViewDocument?.(primary)}
              className="rounded-lg border border-line py-2 text-sm font-medium text-ink hover:bg-surface-muted"
            >
              View Document
            </button>
            <button className="flex items-center justify-center gap-1.5 rounded-lg border border-line py-2 text-sm font-medium text-ink hover:bg-surface-muted">
              <Download className="size-4" />
            </button>
          </div>
          {documents.length > 1 && (
            <button
              onClick={onViewAll}
              className="mt-3 text-sm font-medium text-action hover:text-action-hover"
            >
              View all documents ({documents.length})
            </button>
          )}
        </>
      ) : (
        <p className="text-sm text-ink-soft">No report card uploaded for this record yet.</p>
      )}
    </div>
  )
}
