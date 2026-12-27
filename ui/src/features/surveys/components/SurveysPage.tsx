import { useId } from 'react'
import { useSearchParams } from 'react-router-dom'
import { TabPanel, Tabs } from '@/components/ui/Tabs'
import { BankTab } from './BankTab'
import { CampaignsTab } from './CampaignsTab'
import { TemplatesTab } from './TemplatesTab'

const tabs = [
  { value: 'surveys', label: 'Surveys' },
  { value: 'bank', label: 'Question bank' },
  { value: 'campaigns', label: 'Campaigns' },
]

export function SurveysPage() {
  const tabsId = useId()
  const [params, setParams] = useSearchParams()
  const view = tabs.find(({ value }) => value === params.get('view'))?.value ?? 'surveys'
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-ink">Surveys</h1>
        <p className="text-sm text-ink-soft">Write a survey, send it to graduates in a campaign, and read what they answered.</p>
      </div>
      <Tabs id={tabsId} aria-label="Survey sections" items={tabs} value={view} onChange={(next) => setParams(next === 'surveys' ? {} : { view: next })} />
      <TabPanel id={tabsId} items={tabs} value={view}>
        {view === 'surveys' && <TemplatesTab />}
        {view === 'bank' && <BankTab />}
        {view === 'campaigns' && <CampaignsTab />}
      </TabPanel>
    </div>
  )
}
