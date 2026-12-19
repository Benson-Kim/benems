import { FileText, Download } from 'lucide-react'
import { SidePanel } from '@/components/ui/SidePanel'
import { ModalButton } from '@/components/ui/Modal'
import type { EducationDocument } from '@/lib/educationTypes'

interface Props {
  document: EducationDocument | null
  onClose: () => void
}

export function ViewEducationDocumentPanel({ document, onClose }: Props) {
  if (!document) return null

  return (
    <SidePanel
      open={!!document}
      onClose={onClose}
      title="Document Details"
      footer={
        <>
          <ModalButton variant="secondary" onClick={onClose}>Close</ModalButton>
          <ModalButton variant="primary">
            <span className="flex items-center gap-2">
              <Download className="size-4" /> Download
            </span>
          </ModalButton>
        </>
      }
    >
      <div className="space-y-5">
        <div className="flex items-center gap-3 rounded-lg border border-line p-4">
          <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-brand-red/10 text-brand-red">
            <FileText className="size-5" />
          </span>
          <div className="min-w-0">
            <p className="truncate font-semibold text-ink">{document.name}</p>
            <p className="text-sm text-ink-soft">{document.category}</p>
          </div>
        </div>

        <dl className="space-y-3 rounded-lg border border-line p-4 text-sm">
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Uploaded By</dt>
            <dd className="font-medium text-ink">{document.uploadedBy}</dd>
          </div>
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">Date</dt>
            <dd className="font-medium text-ink">{document.date}</dd>
          </div>
          <div className="flex items-center justify-between">
            <dt className="text-ink-soft">File Size</dt>
            <dd className="font-medium text-ink">{document.size}</dd>
          </div>
        </dl>

        <div className="flex aspect-[3/4] items-center justify-center rounded-lg border border-dashed border-line bg-surface-muted text-sm text-ink-soft">
          Preview not available
        </div>
      </div>
    </SidePanel>
  )
}
