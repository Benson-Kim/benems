import { Braces, Download, FileDown, FileText, FileType, Sheet, type LucideIcon } from 'lucide-react'
import type { MenuItem } from '@/components/ui/Menu'
import type { StepUpAction } from '@/lib/stepUpRetry'
import {
  documentDetails,
  downloadAs,
  downloadFormats,
  recordFormats,
  tableFormats,
  type DocumentLike,
  type DownloadFormat,
} from '@/lib/download'

const formatIcons: Record<DownloadFormat, LucideIcon> = {
  pdf: FileText,
  csv: Sheet,
  word: FileType,
  json: Braces,
}

/** One menu row per format, each with its file extension as the hint. */
export function formatItems(onPick: (format: DownloadFormat) => void, formats: DownloadFormat[] = tableFormats): MenuItem[] {
  return formats.map((format) => ({
    label: downloadFormats[format].label,
    icon: formatIcons[format],
    hint: `.${downloadFormats[format].ext}`,
    onClick: () => onPick(format),
  }))
}

/** A "Download" row that opens the formats in a flyout, for row and record menus. */
export function downloadItem(
  onPick: (format: DownloadFormat) => void,
  formats: DownloadFormat[] = tableFormats,
  label = 'Download as',
): MenuItem {
  return { label, icon: Download, submenu: formatItems(onPick, formats) }
}

/** Runs a download once the person has passed a recent step-up check, such as useStepUpGate's requireStepUp. */
export type StepUpGate = (action: StepUpAction) => void

/**
 * Download choices for a stored document: the file itself when the page can serve it,
 * then its details as a record in PDF, Word or JSON, each behind the step-up gate.
 */
export function documentDownloadItems(doc: DocumentLike, gate: StepUpGate, onOriginal?: () => void): MenuItem[] {
  const details = formatItems((format) => gate(() => downloadAs(documentDetails(doc), format)), recordFormats).map((item, i) => ({
    ...item,
    label: `Details as ${item.label}`,
    divider: Boolean(onOriginal) && i === 0,
  }))
  return onOriginal ? [{ label: 'Original file', icon: FileDown, hint: '.pdf', onClick: onOriginal }, ...details] : details
}

export function documentDownloadItem(doc: DocumentLike, gate: StepUpGate, onOriginal?: () => void): MenuItem {
  return { label: 'Download', icon: Download, submenu: documentDownloadItems(doc, gate, onOriginal) }
}
