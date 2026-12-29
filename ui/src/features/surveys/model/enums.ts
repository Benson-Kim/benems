import type { CampaignMode, CampaignStatus, LeafOperator, QuestionKind, VersionStatus } from '../api/types'

export const QUESTION_KINDS = [
  'single_select',
  'multi_select',
  'likert_scale',
  'numeric',
  'date',
  'short_text',
  'long_text',
  'matrix_grid',
  'evidence_reference',
  'consent_acknowledgment',
] as const satisfies readonly QuestionKind[]

export const kindLabels: Record<QuestionKind, string> = {
  single_select: 'One choice',
  multi_select: 'Several choices',
  likert_scale: 'Scale',
  numeric: 'Number',
  date: 'Date',
  short_text: 'Short text',
  long_text: 'Long text',
  matrix_grid: 'Grid',
  evidence_reference: 'Files',
  consent_acknowledgment: 'Statement to accept',
}

export const operatorLabels: Record<LeafOperator, string> = {
  is_answered: 'is answered',
  is_not_answered: 'is not answered',
  eq: 'is',
  neq: 'is not',
  gt: 'is more than',
  gte: 'is at least',
  lt: 'is less than',
  lte: 'is at most',
  in: 'is one of',
  not_in: 'is none of',
  contains_any: 'includes any of',
  contains_all: 'includes all of',
}

const NEUTRAL = 'bg-surface-muted text-ink-soft'
const GOOD = 'bg-success/10 text-success'

export const versionStates: Record<VersionStatus, { label: string; tone: string }> = {
  draft: { label: 'Draft', tone: 'bg-warning/10 text-warning' },
  published: { label: 'Published', tone: GOOD },
  retired: { label: 'Retired', tone: NEUTRAL },
}

export const CAMPAIGN_STATUSES = ['draft', 'open', 'closed'] as const satisfies readonly CampaignStatus[]
export const campaignStates: Record<CampaignStatus, { label: string; tone: string }> = {
  draft: { label: 'Not open yet', tone: 'bg-warning/10 text-warning' },
  open: { label: 'Open', tone: GOOD },
  closed: { label: 'Closed', tone: NEUTRAL },
}

export const CAMPAIGN_MODES = ['identified', 'anonymous'] as const satisfies readonly CampaignMode[]
export const modeLabels: Record<CampaignMode, string> = { identified: 'With names', anonymous: 'Anonymous' }

// The server refuses anything larger. The same numbers here keep a form from offering it.
export const LIMITS = {
  questions: 100,
  steps: 20,
  stepTitle: 80,
  depth: 6,
  partsPerRule: 32,
  options: 50,
  rows: 20,
  columns: 10,
  files: 5,
  shortText: 280,
  longText: 4000,
  label: 500,
  optionLabel: 200,
  statement: 4000,
  listDepth: 3,
  listStart: 999,
  link: 2000,
  scale: 4,
  title: 200,
  code: 32,
  note: 4000,
  smallestGroup: 5,
} as const
