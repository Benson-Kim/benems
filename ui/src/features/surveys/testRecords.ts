import type { Campaign, Definition, OwnSurvey, Question, ShortText, SingleSelect, TextRun } from './api/types'

const base = { help_text: '', required: true, eligibility_safe: false, bank_version_id: '' }

export const aChoice = (id: string, own: Partial<SingleSelect> = {}): SingleSelect => ({
  ...base,
  id,
  kind: 'single_select',
  label: `Choose ${id}`,
  options: [
    { id: 'yes', label: 'Yes' },
    { id: 'no', label: 'No' },
  ],
  ...own,
})

export const aText = (id: string, own: Partial<ShortText> = {}): ShortText => ({ ...base, id, kind: 'short_text', label: `Write ${id}`, max_length: 280, ...own })

export const aRun = (own: Partial<TextRun>): TextRun => ({ text: '', bold: false, italic: false, link: '', ...own })

/** `follow` is asked only of those who answer yes to `first`. */
export const aDefinition = (questions: Question[] = [aChoice('first'), aText('follow', { required: false })]): Definition => ({
  title: 'Yearly check-in',
  introduction: '',
  questions,
  rules: questions.some(({ id }) => id === 'follow') ? [{ question_id: 'follow', when: { op: 'eq', of: [], question: 'first', value: 'yes', values: [] } }] : [],
  steps: [],
})

export const anOwnSurvey = (own: Partial<OwnSurvey> = {}): OwnSurvey => ({
  id: 'survey-1',
  version: 1,
  title: 'Yearly check-in',
  mode: 'identified',
  status: 'assigned',
  takes_answers: true,
  closes_on: '2026-03-31',
  completed_on: null,
  today: '2026-03-01',
  definition: aDefinition(),
  answers: {},
  ...own,
})

export const aCampaign = (own: Partial<Campaign> = {}): Campaign => ({
  id: 'campaign-1',
  version: 1,
  title: 'Yearly check-in',
  instrument_id: 'instrument-1',
  instrument_code: 'CHECK',
  template_version: 1,
  mode: 'anonymous',
  status: 'open',
  min_k_anonymity: 5,
  opens_at: '2026-01-05T08:00:00Z',
  closes_on: '2026-03-31',
  closed_at: null,
  eligible_count: 40,
  submitted_count: '10-14',
  scope_type: 'ORGANIZATION',
  scope_id: null,
  created_at: '2026-01-05T08:00:00Z',
  updated_at: '2026-01-05T08:00:00Z',
  ...own,
})
