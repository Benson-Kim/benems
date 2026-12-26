import { InfoPanel } from '@/components/ui/InfoPanel'
import type { CampaignMode } from '../api/types'

/** What happens to the answers, said before the first question. */
export function PrivacyNote({ mode }: Readonly<{ mode: CampaignMode }>) {
  if (mode === 'identified') {
    return (
      <InfoPanel title="Your answers are kept with your name">
        <p>Staff who support you can read them. What you have not sent yet can be read by nobody but you.</p>
      </InfoPanel>
    )
  }
  return (
    <InfoPanel title="This survey is anonymous">
      <p>
        Your answers are stored without your name or the day you sent them, and staff see figures for groups of people only. The list of surveys remembers that you have answered, so that nobody
        answers twice. If you write in your own words, leave out names and anything else that points to you.
      </p>
    </InfoPanel>
  )
}
