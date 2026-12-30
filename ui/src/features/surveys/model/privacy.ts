import type { Campaign } from '../api/types'

export interface Privacy {
  label: string
  detail: string
  tone: string
}

const GOOD = 'bg-success/10 text-success'
const WARN = 'bg-warning/10 text-warning'
const BAD = 'bg-danger/10 text-danger'
const PLAIN = 'bg-surface-muted text-ink-soft'
/** Below this many groups, most answers are chosen by too few people to be shown. */
const FEW_GROUPS = 3

type Facts = Pick<Campaign, 'mode' | 'status' | 'min_k_anonymity' | 'eligible_count' | 'submitted_count'>

/** The fewest answers there can be: an open anonymous campaign tells only a range, such as 5-9. */
export const atLeast = (count: string) => Number.parseInt(count, 10) || 0

/** The most answers there can be: 9 for 5-9, and 4 for <5. */
export const atMost = (count: string) => (count.startsWith('<') ? Number.parseInt(count.slice(1), 10) - 1 : Number.parseInt(count.split('-').at(-1) ?? '', 10)) || 0

/** Never more than the campaign reached, which a range such as 5-9 can exceed. */
export function answeredOf({ submitted_count, eligible_count }: Pick<Campaign, 'submitted_count' | 'eligible_count'>): string {
  const [least, most] = submitted_count.split('-').map(Number)
  const answered = most > eligible_count ? [...new Set([least, eligible_count])].join('-') : submitted_count
  return `${answered} of ${eligible_count}`
}

/** How far a campaign's results protect the people who answered. `audience` is whom it would go to, before it opens. */
export function privacyOf(campaign: Facts, audience?: number): Privacy {
  const { mode, status, min_k_anonymity: group } = campaign
  if (mode === 'identified') return { label: 'Names kept', detail: `Staff who may read answers see who gave them. Totals are shown once ${group} people have answered.`, tone: PLAIN }
  const people = status === 'draft' ? audience : campaign.eligible_count
  if (people !== undefined && people < group) {
    return { label: 'Too few people', detail: `It reaches ${people}, and an anonymous campaign needs at least ${group}.`, tone: BAD }
  }
  if (status !== 'draft' && atLeast(campaign.submitted_count) < group) {
    return status === 'open'
      ? { label: atMost(campaign.submitted_count) < group ? `Under ${group} answers so far` : 'Perhaps too few answers so far', detail: `No results are given out unless at least ${group} people answer.`, tone: WARN }
      : { label: 'Results withheld', detail: `Fewer than ${group} people answered, so any figure could point to one of them.`, tone: BAD }
  }
  if (people !== undefined && people < group * FEW_GROUPS) {
    return { label: 'Small group', detail: `It reaches ${people} people, so many figures will be hidden to keep groups of ${group} together.`, tone: WARN }
  }
  return { label: `Anonymous, groups of ${group}`, detail: `A figure is shown only when it stands for ${group} people or more.`, tone: GOOD }
}
