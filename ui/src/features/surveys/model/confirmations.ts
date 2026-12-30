import type { Confirmation } from '@/lib/records/types'
import type { BankItem, Campaign, Instrument, VersionSummary } from '../api/types'
import { atLeast, atMost } from './privacy'

const people = (count: number) => `${count} ${count === 1 ? 'person' : 'people'}`

export const confirmSend = (closing: string): Confirmation => ({
  title: 'Send your answers?',
  consequence: `Once sent, they cannot be changed. If you are not sure yet, go back: what you have entered is kept as a draft, and you can send it until ${closing}.`,
  confirm: 'Send answers',
})

export const confirmPublish = ({ title }: Instrument): Confirmation => ({
  title: `Publish “${title}”?`,
  consequence: 'This version can then be sent out, and its questions can never be changed again. To change them later, start a new draft.',
  confirm: 'Publish',
})

export const confirmDiscard = ({ title }: Instrument): Confirmation => ({
  title: 'Discard this draft?',
  consequence: `The draft of “${title}” is deleted, with every change in it. Published versions stay as they are.`,
  confirm: 'Discard draft',
  permanent: true,
})

export const confirmRetire = ({ template_version, title }: VersionSummary): Confirmation => ({
  title: `Retire version ${template_version} of “${title}”?`,
  consequence: 'No new campaign can use it. Campaigns that already do are not affected. A retired version cannot be brought back, but it can be copied.',
  confirm: 'Retire',
  permanent: true,
})

export const confirmArchiveItem = ({ name }: BankItem): Confirmation => ({
  title: `Archive “${name}”?`,
  consequence: 'It is no longer offered for new surveys. Surveys that already ask it are not affected.',
  confirm: 'Archive',
  needsReason: true,
})

export const confirmRestoreItem = ({ name }: BankItem): Confirmation => ({ title: `Restore “${name}”?`, consequence: 'It is offered for new surveys again.', confirm: 'Restore' })

export const confirmOpen = ({ title, mode, closes_on, min_k_anonymity: group }: Campaign, audience: number, closing: string): Confirmation => ({
  title: `Open “${title}”?`,
  consequence: `It goes to ${people(audience)} now and takes answers until ${closing || closes_on}. ${
    mode === 'anonymous' ? 'Answers are kept without names.' : 'Answers are kept with names.'
  } Whom it goes to, the questions and the privacy settings cannot be changed afterwards.${audience < group ? ` It reaches fewer than ${group} people, so its totals will never be shown.` : ''}`,
  confirm: 'Open campaign',
})

const tooFew = (count: string, group: number) => {
  if (atMost(count) < group) return ` Fewer than ${group} people have answered, so its totals would never be shown.`
  return atLeast(count) < group ? ` Fewer than ${group} people may have answered. If so, its totals would never be shown.` : ''
}

export const confirmClose = ({ title, submitted_count, min_k_anonymity: group }: Campaign): Confirmation => ({
  title: `Close “${title}”?`,
  consequence:
    'Nobody can answer after this, and what people have entered but not sent is lost. A closed campaign cannot be opened again.' +
    tooFew(submitted_count, group),
  confirm: 'Close campaign',
  permanent: true,
})

export const confirmDelete = ({ title }: Campaign): Confirmation => ({ title: `Delete “${title}”?`, consequence: 'It has not been opened, so no answers are lost.', confirm: 'Delete', permanent: true })
