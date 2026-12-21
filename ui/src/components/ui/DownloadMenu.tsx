import type { ReactNode } from 'react'
import { ChevronDown, Download } from 'lucide-react'
import { Menu } from '@/components/ui/Menu'
import { Button } from '@/components/ui/Button'
import type { ButtonSize } from '@/lib/buttonStyles'
import { tableFormats, type DownloadFormat } from '@/lib/download'
import { formatItems } from '@/components/ui/downloadItems'

interface Props {
  onPick: (format: DownloadFormat) => void
  formats?: DownloadFormat[]
  /** defaults to a "Download" button with a chevron */
  trigger?: ReactNode
  label?: string
  disabled?: boolean
  align?: 'left' | 'right'
  size?: ButtonSize
}

/** A button that opens a menu of file formats. */
export function DownloadMenu({ onPick, formats = tableFormats, trigger, label = 'Download', disabled, align = 'right', size }: Readonly<Props>) {
  return (
    <Menu
      align={align}
      width="min-w-44"
      disabled={disabled}
      aria-label={`${label} formats`}
      trigger={
        trigger ?? (
          <Button type="button" size={size} disabled={disabled}>
            <Download className="size-4" aria-hidden="true" /> {label} <ChevronDown className="size-3.5" aria-hidden="true" />
          </Button>
        )
      }
      sections={[{ label: 'Download as', items: formatItems(onPick, formats) }]}
    />
  )
}
