import { downloadItem } from '@/components/ui/downloadItems'
import type { DownloadFormat } from '@/lib/download'
import type { ReportRow } from '@/lib/reports'

export type RequestDownload = (report: ReportRow, format: DownloadFormat) => void

/** The row menu offers the same download request as the Download column, never a path of its own. */
export const reportMenu = (requestDownload: RequestDownload) => (r: ReportRow) => [downloadItem((format) => requestDownload(r, format))]
