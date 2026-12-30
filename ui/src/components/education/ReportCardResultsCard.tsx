import { FileText, Download, FileCheck } from 'lucide-react'
import type { EducationDocument } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { Menu } from '@/components/ui/Menu'
import { documentDownloadItems } from '@/components/ui/downloadItems'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

interface Props {
  documents: EducationDocument[]
  onViewDocument?: (doc: EducationDocument) => void
  onViewAll?: () => void
}

export function ReportCardResultsCard({ documents, onViewDocument, onViewAll }: Readonly<Props>) {
  const primary = documents[0]
  const stepUp = useStepUpGate('download these document details')
  const user = useSignedInUser()
  const canExport = can(user, 'export.request', { grantExpiresAt: user.grantExpiresAt })

  return (
    <div className="rounded-xl border border-line bg-surface p-4">
      <div className="mb-4 flex items-center gap-2.5">
        <span aria-hidden="true" className="flex size-8 items-center justify-center rounded-lg bg-action/10 text-action">
          <FileCheck className="size-4" />
        </span>
        <h2 className="text-sm font-semibold text-ink">Report Card / Results</h2>
      </div>

      {primary ? (
        <>
          <div className="flex items-start gap-3 rounded-lg border border-line p-3">
            <span className="flex size-10 shrink-0 items-center justify-center rounded bg-action/10 text-[0.625rem] font-bold text-action">
              <FileText className="size-5" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-ink">{primary.name}</p>
              <p className="text-xs text-ink-soft">Uploaded by {primary.uploadedBy}</p>
              <p className="text-xs text-ink-soft">{primary.date} &middot; {primary.size}</p>
            </div>
          </div>
          <div className={`mt-3 grid gap-2.5 ${canExport ? 'grid-cols-2' : 'grid-cols-1'}`}>
            <Button
              onClick={() => onViewDocument?.(primary)}
            >
              View Document
            </Button>
            {canExport && (
              <Menu
                width="min-w-44"
                aria-label="Download document"
                trigger={
                  <Button aria-label="Download document" className="w-full">
                    <Download className="size-4" aria-hidden="true" />
                  </Button>
                }
                sections={[
                  {
                    label: 'Download',
                    items: documentDownloadItems(primary, stepUp.requireStepUp, onViewDocument ? () => onViewDocument(primary) : undefined),
                  },
                ]}
              />
            )}
          </div>
          {documents.length > 1 && (
            <Button
              onClick={onViewAll} variant="link" className="mt-3"
            >
              View all documents ({documents.length})
            </Button>
          )}
        </>
      ) : (
        <p className="text-xs text-ink-soft">No report card uploaded for this record yet.</p>
      )}
      {stepUp.modal}
    </div>
  )
}
