import { useId, useState } from 'react'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { organizationContext } from '@/lib/authContext'
import { orgTodayIso } from '@/lib/dates'
import { refusal } from '@/lib/permissions'
import { useSignedInUser } from '@/lib/session'
import { useFiscalYears, useLedgerAccess } from '../hooks/useLedger'
import { recordingWarning } from '../model/ledgerViews'
import { ChartOfAccounts } from './ChartOfAccounts'
import { FiscalPeriods } from './FiscalPeriods'
import { JournalEntries } from './JournalEntries'
import { JournalVouchers } from './JournalVouchers'
import { ErrorNote, QuietNote } from './parts'
import { TrialBalanceSheet } from './TrialBalanceSheet'

const tabs = [
  { value: 'entries', label: 'Entries' },
  { value: 'vouchers', label: 'Vouchers' },
  { value: 'balance', label: 'Trial balance' },
  { value: 'accounts', label: 'Accounts' },
  { value: 'periods', label: 'Fiscal periods' },
]
const sheets: Record<string, () => React.ReactNode> = {
  entries: JournalEntries,
  vouchers: JournalVouchers,
  balance: TrialBalanceSheet,
  accounts: ChartOfAccounts,
  periods: FiscalPeriods,
}

/** The organization's general ledger. */
export function LedgerWorkbench() {
  const user = useSignedInUser()
  const { canView } = useLedgerAccess()
  if (!canView) return <ErrorNote message={refusal(user, 'finance.ledger.view', organizationContext())} />
  return <Workbench />
}

function Workbench() {
  const id = useId()
  const [tab, setTab] = useState('entries')
  const Sheet = sheets[tab]
  const years = useFiscalYears()
  const warning = years.data ? recordingWarning(years.data.items, orgTodayIso()) : null
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-2xl font-bold text-ink">General ledger</h1>
        <QuietNote>Every payment and receipt, counted twice so the accounts always add up. Entries are kept for good: a mistake is undone with a second entry.</QuietNote>
      </div>
      {warning && (
        <p role="status" className="text-sm text-warning">
          {warning}
        </p>
      )}
      <Tabs id={id} items={tabs} value={tab} onChange={setTab} aria-label="General ledger" />
      <TabPanel id={id} items={tabs} value={tab}>
        <Sheet />
      </TabPanel>
    </div>
  )
}
