import { InfoPanel } from '@/components/ui/InfoPanel'

/** The server keeps no event finances, and an empty table of money would read as a fact. */
export function FinanceNotice({ what }: Readonly<{ what: string }>) {
  return (
    <InfoPanel title={what}>
      <p>Not available yet. The server does not keep these, so none are shown rather than wrong ones.</p>
    </InfoPanel>
  )
}
