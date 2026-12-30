import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Plus } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { FilterSelect } from '@/components/ui/FilterSelect'
import { StatusPill } from '@/components/ui/StatusPill'
import { Table, type Column } from '@/components/ui/Table'
import { formatDate } from '@/lib/dates'
import type { Campaign, CampaignStatus } from '../api/types'
import { useCampaigns } from '../hooks/queries'
import { useSurveysAccess } from '../hooks/useSurveysAccess'
import { CAMPAIGN_STATUSES, campaignStates } from '../model/enums'
import { answeredOf } from '../model/privacy'
import { CAMPAIGN_WORDS, failureOf } from '../model/errors'
import { CampaignFormDrawer } from './CampaignFormDrawer'
import { LoadFailure, LoadMore } from './parts'
import { PrivacyBadge } from './PrivacyBadge'

const columns: Column<Campaign>[] = [
  { header: 'Campaign', accessor: (c) => <span className="font-semibold">{c.title}</span> },
  { header: 'Survey', accessor: (c) => <span className="whitespace-nowrap">{`${c.instrument_code}, version ${c.template_version}`}</span> },
  { header: 'State', accessor: (c) => <StatusPill {...campaignStates[c.status]} /> },
  { header: 'Answered', accessor: (c) => (c.status === 'draft' ? <span className="text-ink-soft">Not sent</span> : <span className="whitespace-nowrap tabular-nums">{answeredOf(c)}</span>) },
  { header: 'Privacy', accessor: (c) => <PrivacyBadge campaign={c} /> },
  { header: 'Closes', accessor: (c) => <span className="whitespace-nowrap tabular-nums">{formatDate(c.closes_on)}</span> },
]

export function CampaignsTab() {
  const navigate = useNavigate()
  const { canManage } = useSurveysAccess()
  const [status, setStatus] = useState<CampaignStatus | 'all'>('all')
  const { list, rows } = useCampaigns(status === 'all' ? '' : status)
  const [isAdding, setIsAdding] = useState(false)
  const open = ({ id }: Campaign) => void navigate(`/surveys/campaigns/${encodeURIComponent(id)}`)
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <FilterSelect label="State" allLabel="All states" value={status} options={CAMPAIGN_STATUSES} optionLabel={(one) => campaignStates[one].label} onChange={setStatus} className="md:w-44" />
        {canManage && (
          <Button variant="primary" className="ml-auto" onClick={() => setIsAdding(true)}>
            <Plus className="size-4" aria-hidden="true" />
            New campaign
          </Button>
        )}
      </div>
      {list.isError ? (
        <LoadFailure message={failureOf(list.error, 'Campaigns could not be loaded. Try again shortly.', CAMPAIGN_WORDS).message} retry={list.refetch} busy={list.isFetching} />
      ) : (
        <>
          <Table columns={columns} rows={rows} rowKey={(c) => c.id} loading={list.isPending} emptyMessage="No campaigns yet." onRowClick={open} />
          <LoadMore list={list} what="campaigns" />
        </>
      )}
      {isAdding && <CampaignFormDrawer campaign={null} onClose={() => setIsAdding(false)} onSaved={open} />}
    </div>
  )
}
