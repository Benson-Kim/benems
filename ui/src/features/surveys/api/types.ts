import type { StoredFile } from '@/lib/records/files'
import type { ChangeOptions, CursorPage, WriteOptions } from '@/lib/records/types'

export type { ChangeOptions, CursorPage, WriteOptions }
export type StoredFileList = readonly StoredFile[]

// --- Questions

export interface Choice {
  id: string
  label: string
}

interface QuestionBase {
  id: string
  label: string
  help_text: string
  required: boolean
  eligibility_safe: boolean
  bank_version_id: string
}

export interface SingleSelect extends QuestionBase {
  kind: 'single_select'
  options: Choice[]
}
export interface MultiSelect extends QuestionBase {
  kind: 'multi_select'
  options: Choice[]
  min_selected: number
  max_selected: number | null
  exclusive: string[]
}
export interface LikertScale extends QuestionBase {
  kind: 'likert_scale'
  min_value: number
  max_value: number
  min_label: string
  max_label: string
  allow_na: boolean
}
export interface Numeric extends QuestionBase {
  kind: 'numeric'
  min_value: string
  max_value: string
  scale: number
  unit: string
}
export interface DateBound {
  on: string
  days_from_today: number | null
}
export interface DateQuestion extends QuestionBase {
  kind: 'date'
  earliest: DateBound | null
  latest: DateBound | null
}
export interface ShortText extends QuestionBase {
  kind: 'short_text'
  max_length: number
}
export interface LongText extends QuestionBase {
  kind: 'long_text'
  max_length: number
}
export interface MatrixGrid extends QuestionBase {
  kind: 'matrix_grid'
  rows: Choice[]
  columns: Choice[]
  require_all_rows: boolean
}
export interface EvidenceReference extends QuestionBase {
  kind: 'evidence_reference'
  max_files: number
}
export interface ConsentAcknowledgment extends QuestionBase {
  kind: 'consent_acknowledgment'
  statement_text: string
  policy_version: string
  must_accept: boolean
  statement_sha256: string
}

export type Question =
  | SingleSelect
  | MultiSelect
  | LikertScale
  | Numeric
  | DateQuestion
  | ShortText
  | LongText
  | MatrixGrid
  | EvidenceReference
  | ConsentAcknowledgment
export type QuestionKind = Question['kind']

// --- Conditions

export type GroupOperator = 'all' | 'any' | 'not'
export type LeafOperator = 'is_answered' | 'is_not_answered' | 'eq' | 'neq' | 'gt' | 'gte' | 'lt' | 'lte' | 'in' | 'not_in' | 'contains_any' | 'contains_all'

/** `all`, `any` and `not` hold conditions in `of`. Every other operator reads one `question`. */
export interface Condition {
  op: GroupOperator | LeafOperator
  of: Condition[]
  question: string
  value: string
  values: string[]
}

/** Questions shown together, from this one up to where the next step starts. */
export interface Step {
  title: string
  first_question: string
}

export interface Rule {
  question_id: string
  when: Condition
}

// --- Formatted text

/** Words that look alike. A line feed is a line break. */
export interface TextRun {
  text: string
  bold: boolean
  italic: boolean
  /** A web or email address, or empty. */
  link: string
}
export interface TextParagraph {
  kind: 'paragraph'
  runs: TextRun[]
}
export interface TextHeading {
  kind: 'heading'
  level: 2 | 3
  runs: TextRun[]
}
export interface TextListItem {
  runs: TextRun[]
  lists: TextList[]
}
export interface TextList {
  kind: 'list'
  ordered: boolean
  start: number
  items: TextListItem[]
}
export type TextBlock = TextParagraph | TextHeading | TextList
export interface RichText {
  blocks: TextBlock[]
}

export interface Definition {
  title: string
  /** Plain text, shown as it was typed, or a formatted document. */
  introduction: string | RichText
  questions: Question[]
  rules: Rule[]
  /** None: every question is on one page. Else the first one starts with the first question. */
  steps: Step[]
}

export interface Problem {
  code: string
  question_id: string
  message: string
}

export type Answer = string | string[] | Record<string, string | boolean>
export type Answers = Record<string, Answer>

// --- Staff records

export interface Scope {
  scope_type: string
  scope_id: string | null
}

export interface BankItem extends Scope {
  id: string
  version: number
  name: string
  kind: QuestionKind
  latest_number: number
  latest_version_id: string
  question: Question
  archived_at: string | null
  archive_reason: string
  updated_at: string
}

export interface BankVersion {
  id: string
  number: number
  question: Question
  created_at: string
}

export type VersionStatus = 'draft' | 'published' | 'retired'

export interface VersionSummary {
  id: string
  template_version: number
  status: VersionStatus
  title: string
  question_count: number
  created_at: string
  published_at: string | null
  retired_at: string | null
}

export interface SurveyVersion extends VersionSummary {
  instrument_id: string
  definition: Definition
}

export interface Instrument extends Scope {
  id: string
  version: number
  code: string
  title: string
  /** Newest first. */
  versions: VersionSummary[]
  updated_at: string
}

export type CampaignMode = 'identified' | 'anonymous'
export type CampaignStatus = 'draft' | 'open' | 'closed'

export interface CampaignTerms {
  title: string
  mode: CampaignMode
  min_k_anonymity: number
  closes_on: string
}

export interface CampaignInput extends CampaignTerms, Scope {
  instrument_id: string
  template_version: number
}

export interface Campaign extends CampaignInput {
  id: string
  version: number
  instrument_code: string
  status: CampaignStatus
  opens_at: string | null
  closed_at: string | null
  eligible_count: number
  /** A range such as 5-9 while an anonymous campaign is open, else exact. */
  submitted_count: string
  created_at: string
  updated_at: string
}

export interface ResultCell {
  option_id: string
  label: string
  row_id: string
  row_label: string
  /** Null when it could tell what a few people answered or, in an anonymous campaign, what everybody did. */
  count: number | null
}

export interface QuestionResult {
  question_id: string
  label: string
  kind: QuestionKind
  answered: number | null
  has_mean: boolean
  /** Null when there is none or it is left out. */
  mean: string | null
  cells: ResultCell[]
}

export interface Results {
  campaign_id: string
  submitted_count: number
  min_k_anonymity: number
  questions: QuestionResult[]
}

export interface AnswerSetSummary {
  id: string
  campaign_id: string
  beneficiary_id: string
  kh_code: string
  full_name: string
  submitted_at: string
}

export interface AnswerSet extends AnswerSetSummary {
  definition: Definition
  answers: Answers
  /** Without a name for someone who may read the answers but not open the file. */
  files: { question_id: string; document_id: string; file_name: string | null }[]
}

export interface Remark {
  id: string
  body: string
  author_id: string
  created_at: string
}

// --- The respondent's own surveys

export interface OwnSurveySummary {
  id: string
  version: number
  title: string
  mode: CampaignMode
  status: 'assigned' | 'completed' | 'withdrawn'
  takes_answers: boolean
  closes_on: string
  /** Never set for an anonymous survey. */
  completed_on: string | null
}

export interface OwnSurvey extends OwnSurveySummary {
  /** The server's date, which date questions are checked against. */
  today: string
  definition: Definition
  answers: Answers
}

/** A place a new record can belong to. An empty id is the whole organization. */
export interface Place {
  id: string
  type: string
  name: string
}

/** A number of the system that a survey's text names in single braces. */
export interface Figure {
  key: string
  label: string
  /** The number now, or a limit such as “fewer than 5”. */
  words: string
}

export interface SurveysApi {
  listBankItems: (query: { kind: string; archived: boolean }, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<BankItem>>
  listBankVersions: (id: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<BankVersion>>
  createBankItem: (input: { name: string; question: Question } & Scope, options: WriteOptions) => Promise<BankItem>
  renameBankItem: (id: string, name: string, options: ChangeOptions) => Promise<BankItem>
  rewordBankItem: (id: string, question: Question, options: ChangeOptions) => Promise<BankItem>
  archiveBankItem: (id: string, reason: string, options: ChangeOptions) => Promise<BankItem>
  restoreBankItem: (id: string, options: ChangeOptions) => Promise<BankItem>

  checkDefinition: (definition: Definition, signal?: AbortSignal) => Promise<{ problems: Problem[] }>
  listFigures: (signal?: AbortSignal) => Promise<Figure[]>
  listInstruments: (cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<Instrument>>
  getInstrument: (id: string, signal?: AbortSignal) => Promise<Instrument>
  getVersion: (instrumentId: string, versionId: string, signal?: AbortSignal) => Promise<SurveyVersion>
  createInstrument: (input: { code: string; definition: Definition } & Scope, options: WriteOptions) => Promise<Instrument>
  saveDraft: (id: string, definition: Definition, options: ChangeOptions) => Promise<Instrument>
  discardDraft: (id: string, options: ChangeOptions) => Promise<Instrument>
  publish: (id: string, options: ChangeOptions) => Promise<Instrument>
  clone: (id: string, input: { code: string; version_id: string } & Scope, options: WriteOptions) => Promise<Instrument>
  retireVersion: (id: string, versionId: string, options: ChangeOptions) => Promise<Instrument>

  listCampaigns: (status: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<Campaign>>
  getCampaign: (id: string, signal?: AbortSignal) => Promise<Campaign>
  createCampaign: (input: CampaignInput, options: WriteOptions) => Promise<Campaign>
  updateCampaign: (id: string, changes: Partial<CampaignTerms>, options: ChangeOptions) => Promise<Campaign>
  deleteCampaign: (id: string, options: ChangeOptions) => Promise<void>
  countAudience: (id: string, signal?: AbortSignal) => Promise<{ eligible_count: number }>
  openCampaign: (id: string, options: ChangeOptions) => Promise<Campaign>
  closeCampaign: (id: string, options: ChangeOptions) => Promise<Campaign>
  getResults: (id: string, signal?: AbortSignal) => Promise<Results>
  downloadResults: (id: string) => Promise<Blob>
  listAnswerSets: (campaignId: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<AnswerSetSummary>>
  getAnswerSet: (id: string, signal?: AbortSignal) => Promise<AnswerSet>
  listRemarks: (id: string, cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<Remark>>
  addRemark: (id: string, body: string, options: WriteOptions) => Promise<Remark>
  listPlaces: (signal?: AbortSignal) => Promise<Place[]>

  listOwnSurveys: (cursor: string | null, signal?: AbortSignal) => Promise<CursorPage<OwnSurveySummary>>
  getOwnSurvey: (id: string, signal?: AbortSignal) => Promise<OwnSurvey>
  saveOwnAnswers: (id: string, answers: Answers, version: number) => Promise<OwnSurvey>
  sendOwnAnswers: (id: string, answers: Answers, version: number) => Promise<OwnSurvey>
  listOwnFiles: (surveyId: string, signal?: AbortSignal) => Promise<StoredFile[]>
  addFile: (surveyId: string, fileName: string, options: WriteOptions) => Promise<StoredFile>
  sendFile: (id: string, file: File, signal?: AbortSignal) => Promise<StoredFile>
  getFile: (id: string, signal?: AbortSignal) => Promise<StoredFile>
  openFile: (id: string) => Promise<void>
}
