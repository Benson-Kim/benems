import type { ReactNode } from 'react'
import { InfoPanel } from '@/components/ui/InfoPanel'
import { isServerApiMode } from '@/lib/apiMode'

/**
 * Pages worked out from sample records. Against the server they would present samples, or empty
 * counts, as facts about real people, so they say so instead.
 */
export function DemoFigures({ title, instead, children }: Readonly<{ title: string; /** The way to pages that do hold the server's records. */ instead?: ReactNode; children: ReactNode }>) {
  if (!isServerApiMode) return children
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold text-ink">{title}</h1>
      <InfoPanel title="Not available yet">
        <p>These figures are not kept on the server yet, so none are shown rather than wrong ones.</p>
        {instead}
      </InfoPanel>
    </div>
  )
}
