import { Loaded } from '@/components/records/Loaded'
import { PageHeading } from '@/components/records/PageHeading'
import { useSponsorshipOffers } from '../hooks/queries'
import { AdultSponsorshipConsentCard } from './AdultSponsorshipConsentCard'

export function OwnSponsorshipPage() {
  return (
    <div className="max-w-3xl space-y-6">
      <PageHeading title="My sponsors">You decide whether a donor who supports your programme reads anything about you. You can stop at any time.</PageHeading>
      <Loaded query={useSponsorshipOffers()} what="Your sponsors">
        {(offers) =>
          offers.length === 0 ? (
            <p className="text-sm text-ink-soft">No donor can ask to read about you.</p>
          ) : (
            offers.map((one) => <AdultSponsorshipConsentCard key={one.donor_id} offer={one} />)
          )
        }
      </Loaded>
    </div>
  )
}
