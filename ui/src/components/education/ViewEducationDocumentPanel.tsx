import { FileText, Download, ChevronDown } from 'lucide-react'
import { SidePanel } from '@/components/ui/SidePanel'
import type { EducationDocument } from '@/lib/educationTypes'
import { Button } from '@/components/ui/Button'
import { Menu } from '@/components/ui/Menu'
import { documentDownloadItems } from '@/components/ui/downloadItems'
import { useKept } from '@/components/ui/usePresence'
import { useStepUpGate } from '@/components/auth/useStepUpGate'
import { can } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'

interface Props {
  document: EducationDocument | null
  onClose: () => void
}

export function ViewEducationDocumentPanel({ document: current, onClose }: Readonly<Props>) {
  // Kept while the dialog animates closed after the parent clears it
  const document = useKept(current)
  const stepUp = useStepUpGate('download these document details')
  const user = useSignedInUser()
  const canExport = can(user, 'export.request', { grantExpiresAt: user.grantExpiresAt })
  if (!document) return null

  return (
    <SidePanel
      open={!!current}
      onClose={onClose}
      title="Document Details"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>Close</Button>
          {canExport && (
            <Menu
              width="min-w-44"
              aria-label="Download document"
              trigger={
                <Button variant="primary">
                  <Download className="size-4" aria-hidden="true" /> Download <ChevronDown className="size-3.5" aria-hidden="true" />
                </Button>
              }
              sections={[{ label: 'Download', items: documentDownloadItems(document, stepUp.requireStepUp) }]}
            />
          )}
          {stepUp.modal}
        </>
      }
    >
      <div className="space-y-5">
        <div className="flex items-center gap-3 rounded-lg border border-line p-4">
          <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-action/10 text-action">
            <FileText className="size-5" />
          </span>
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-ink">{document.name}</p>
            <p className="text-xs text-ink-soft">{document.category}</p>
          </div>
        </div>

        <dl className="space-y-3 rounded-lg border border-line p-4 text-sm">
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Uploaded By</dt>
            <dd className="font-medium text-ink">{document.uploadedBy}</dd>
          </div>
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Date</dt>
            <dd className="font-medium tabular-nums text-ink">{document.date}</dd>
          </div>
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">File Size</dt>
            <dd className="font-medium tabular-nums text-ink">{document.size}</dd>
          </div>
        </dl>

        <div className="flex aspect-[3/4] items-center justify-center rounded-lg border border-dashed border-line bg-surface-muted text-sm text-ink-soft">
          Preview not available
        </div>
      </div>
    </SidePanel>
  )
}
