import type { ComponentProps, ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DutyScope } from '@/lib/missionTypes'
import { canAccessPage } from '@/lib/permissions'
import { signedInUser, signInSession, signOutSession } from '@/lib/session'
import { NotFoundError } from '@/lib/storeTypes'
import { stubMemoryStorage } from '@/lib/testStorage'
import { surveysKeys } from './api/keys'
import type { Instrument, Question, Results, VersionStatus } from './api/types'
import { AnswerForm } from './components/AnswerForm'
import { GivenAnswers } from './components/AnswerSetDrawer'
import { FigureSelect } from './components/FigureSelect'
import { FiguresNote } from './components/FiguresNote'
import { PlaceSelect } from './components/PlaceSelect'
import { SaveBanner } from './components/SaveBanner'
import { useChosenPlace } from './hooks/useChosenPlace'
import { CampaignPage, OwnSurveyPage, OwnSurveysPage, SurveyPage, SurveysPage } from './index'
import { readAnswers } from './model/answers'
import { blankQuestion } from './model/drafts'
import { QUESTION_KINDS } from './model/enums'
import { aCampaign, aChoice, aDefinition, anOwnSurvey, aText } from './testRecords'

vi.mock('@/lib/apiMode', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/apiMode')>()),
  apiMode: 'api',
  apiBaseUrl: '/api/v1',
  isApiMode: true,
  isServerApiMode: true,
}))

const org: DutyScope[] = [{ kind: 'ORGANIZATION' }]
const signIn = (role: string, scope: DutyScope[] = org) => signInSession({ memberId: 'member-1', name: 'Amani Test', initials: 'AT', role, scope })
const listOf = <T,>(...items: T[]) => ({ pages: [{ items, next_cursor: null }], pageParams: [null] })
type Fill = (client: QueryClient, keys: ReturnType<typeof surveysKeys>) => void

function within(fill: Fill, children: ReactNode) {
  const client = new QueryClient()
  fill(client, surveysKeys(signedInUser.sessionEpoch))
  return renderToStaticMarkup(<QueryClientProvider client={client}>{children}</QueryClientProvider>)
}

function Chosen({ toSendTo }: Readonly<{ toSendTo: boolean }>) {
  const place = useChosenPlace(null, toSendTo)
  return (
    <>
      <p>{place ? `${place.scope_type}:${place.scope_id}` : 'nothing chosen'}</p>
      <PlaceSelect toSendTo={toSendTo} value={place} onChange={() => undefined} />
    </>
  )
}

function render(link: string, fill: Fill = () => undefined) {
  const client = new QueryClient()
  fill(client, surveysKeys(signedInUser.sessionEpoch))
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[link]}>
        <Routes>
          <Route path="/surveys" element={<SurveysPage />} />
          <Route path="/surveys/campaigns/:campaignId" element={<CampaignPage />} />
          <Route path="/surveys/:instrumentId" element={<SurveyPage />} />
          <Route path="/my/surveys" element={<OwnSurveysPage />} />
          <Route path="/my/surveys/:surveyId" element={<OwnSurveyPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const aVersion = (number: number, status: VersionStatus) => ({ id: `version-${number}`, template_version: number, status, title: 'Yearly check-in', question_count: 2, created_at: '2026-01-05T08:00:00Z', published_at: null, retired_at: null })
const anInstrument = (...states: VersionStatus[]): Instrument => ({
  id: 'instrument-1',
  version: 4,
  code: 'CHECK',
  title: 'Yearly check-in',
  versions: states.map((status, index) => aVersion(states.length - index, status)),
  updated_at: '2026-01-05T08:00:00Z',
  scope_type: 'ORGANIZATION',
  scope_id: null,
})
const withSurvey = (instrument: Instrument): Fill => (client, keys) => {
  client.setQueryData(keys.instrument(instrument.id), instrument)
  for (const version of instrument.versions) client.setQueryData(keys.version(version.id, instrument.version), { ...version, instrument_id: instrument.id, definition: aDefinition() })
}

const results: Results = {
  campaign_id: 'campaign-1',
  submitted_count: 12,
  min_k_anonymity: 5,
  questions: [{ question_id: 'first', label: 'Choose first', kind: 'single_select', answered: 12, has_mean: false, mean: null, cells: [
    { option_id: 'yes', label: 'Yes', row_id: '', row_label: '', count: null },
    { option_id: 'no', label: 'No', row_id: '', row_label: '', count: null },
  ] }, { question_id: 'second', label: 'How many?', kind: 'numeric', answered: 12, has_mean: true, mean: null, cells: [] }],
}

beforeEach(() => {
  stubMemoryStorage()
  signIn('System Admin')
})
afterEach(() => {
  signOutSession()
  vi.unstubAllGlobals()
})

describe('who reaches the pages', () => {
  it.each([
    ['System Admin', true],
    ['Records steward', true],
    ['Mentor or survey coordinator', true],
    ['Event coordinator', false],
    ['Access administrator', false],
  ])('%s: %s', (role, allowed) => {
    signIn(role)
    expect(canAccessPage(signedInUser, 'Beneficiaries', '/surveys')).toBe(allowed)
  })

  it('offers nothing to change to somebody who may only read', () => {
    signIn('Records steward')
    expect(render('/surveys')).not.toContain('New survey')
    expect(render('/surveys?view=bank')).not.toContain('Add question')
    expect(render('/surveys?view=campaigns')).not.toContain('New campaign')
    expect(render('/surveys/instrument-1', withSurvey(anInstrument('draft')))).not.toMatch(/Save draft|Publish</)
  })
})

describe('the builder', () => {
  it('offers to publish a draft, and to discard it only when an earlier version stays', () => {
    const only = render('/surveys/instrument-1', withSurvey(anInstrument('draft')))
    expect(only).toContain('Publish')
    expect(only).not.toContain('Discard draft')
    expect(render('/surveys/instrument-1', withSurvey(anInstrument('draft', 'published')))).toContain('Discard draft')
  })

  it('starts a draft from a published version and keeps older ones for reading', () => {
    const fill = withSurvey(anInstrument('published', 'published'))
    expect(render('/surveys/instrument-1', fill)).toContain('Any change starts a new draft.')
    const older = render('/surveys/instrument-1?version=1', fill)
    expect(older).toContain('Choose first')
    expect(older).not.toContain('Save draft')
  })

  it('offers a campaign only to places with graduates of their own', () => {
    const places = [
      { id: 'school-1', type: 'SCHOOL', name: 'Kaaga' },
      { id: 'event-1', type: 'EVENT', name: 'April visit' },
    ]
    const shown = (toSendTo: boolean, from = places) =>
      within((client, keys) => client.setQueryData(keys.places, from), <Chosen toSendTo={toSendTo} />)
    expect(shown(true)).toContain('SCHOOL:school-1')
    expect(shown(false)).toContain('nothing chosen')
    expect(shown(true, places.slice(1))).toContain('None of the places you have access to has graduates of its own.')
  })

  it('draws how questions lead to each other', () => {
    expect(render('/surveys/instrument-1', withSurvey(anInstrument('draft')))).toContain('aria-label="Question 2: Write follow"')
  })
})

describe('a campaign', () => {
  const withCampaign = (own = {}, more: Fill = () => undefined): Fill => (client, keys) => {
    client.setQueryData(keys.campaign('campaign-1'), aCampaign(own))
    more(client, keys)
  }
  const link = '/surveys/campaigns/campaign-1'

  it('cannot open for a group too small to hide in', () => {
    const page = render(link, withCampaign({ status: 'draft', submitted_count: '0' }, (client, keys) => client.setQueryData(keys.audience('campaign-1'), { eligible_count: 4 })))
    expect(page).toContain('Too few people')
    expect(page).toMatch(/<button[^>]*disabled=""[^>]*>Open campaign/)
  })

  it('shows neither figures nor who answered while it is open and anonymous', () => {
    const page = render(link, withCampaign({}, (client, keys) => client.setQueryData(keys.results('campaign-1'), results)))
    expect(page).toContain('10-14 of 40')
    expect(page).toContain('once it has closed')
    expect(page).not.toMatch(/Choose first|Who has answered|Download as CSV/)
  })

  it('says that a figure is hidden instead of showing nothing', () => {
    const page = render(link, withCampaign({ status: 'closed', submitted_count: '12' }, (client, keys) => client.setQueryData(keys.results('campaign-1'), results)))
    expect(page.match(/>Hidden</g)).toHaveLength(2)
    expect(page.match(/average/g)).toHaveLength(1)
    expect(page).toContain('Answered: 12, average Hidden')
    expect(page).not.toContain('Who has answered')
  })

  it('says that a file was sent to somebody who cannot open it, and shows what followed from it', () => {
    const questions = [{ ...blankQuestion('evidence_reference', 'proof'), required: false }, { ...aText('about'), label: 'What is in it?' }]
    const definition = { ...aDefinition(questions), rules: [{ question_id: 'about', when: { op: 'is_answered' as const, of: [], question: 'proof', value: '', values: [] } }] }
    const summary = { id: 'set-1', campaign_id: 'campaign-1', beneficiary_id: 'graduate-1', kh_code: 'KH-0001', full_name: 'Amani Test', submitted_at: '2026-01-05T08:00:00Z' }
    const files = [{ question_id: 'proof', document_id: 'file-1', file_name: null }]
    const html = within(() => undefined, <GivenAnswers given={{ ...summary, definition, answers: { about: 'A letter' }, files }} />)
    expect(html).toContain('A file was sent. Your access does not cover opening it.')
    expect(html).toContain('What is in it?')
    expect(html).toContain('A letter')
    expect(html).not.toContain('Not answered')
    expect(html).not.toContain('<button')
  })

  it('lists who answered only when names are kept', () => {
    const row = { id: 'set-1', campaign_id: 'campaign-1', beneficiary_id: 'b-1', kh_code: 'KH-1', full_name: 'Amani Test', submitted_at: '2026-01-06T08:00:00Z' }
    const page = render(link, withCampaign({ mode: 'identified', submitted_count: '1' }, (client, keys) => client.setQueryData(keys.answerSets('campaign-1'), listOf(row))))
    expect(page).toContain('Who has answered')
    expect(page).toContain('KH-1')
  })
})

describe('answering', () => {
  const withOwn = (own = {}): Fill => (client, keys) => client.setQueryData(keys.ownSurvey('survey-1'), anOwnSurvey(own))
  const link = '/my/surveys/survey-1'

  it('shows only the questions the answers lead to', () => {
    expect(render(link, withOwn())).not.toContain('Write follow')
    expect(render(link, withOwn({ answers: { first: 'yes' } }))).toContain('Write follow')
  })

  describe('with steps', () => {
    const steps = [
      { title: 'About you', first_question: 'first' },
      { title: 'Money', first_question: 'later' },
    ]
    const definition = { ...aDefinition([aChoice('first'), aText('later')]), introduction: 'Welcome', steps }

    it('shows one step at a time, with the way on', () => {
      const page = render(link, withOwn({ definition }))
      expect(page).toMatch(/Step 1 of 2:.*About you/)
      expect(page).toContain('Welcome')
      expect(page).toContain('Next')
      expect(page).not.toContain('Write later')
      expect(page).not.toContain('Send answers')
    })

    it('opens where somebody left off, without the introduction', () => {
      const page = render(link, withOwn({ definition, answers: { first: 'yes' } }))
      expect(page).toMatch(/Step 2 of 2:.*Money/)
      expect(page).toContain('Write later')
      expect(page).toContain('Send answers')
      expect(page).not.toContain('Welcome')
    })
  })

  it('says before the first question what happens to the answers', () => {
    expect(render(link, withOwn())).toContain('Your answers are kept with your name')
    expect(render(link, withOwn({ mode: 'anonymous' }))).toContain('This survey is anonymous')
  })

  it('takes nothing once it is sent or closed', () => {
    expect(render(link, withOwn({ status: 'completed', takes_answers: false }))).toContain('Your answers have been sent')
    expect(render(link, withOwn({ takes_answers: false }))).not.toContain('Send answers')
  })

  it('keeps nothing in the browser’s storage', () => {
    const storage = stubMemoryStorage()
    render(link, withOwn({ answers: { first: 'yes', follow: 'private words' } }))
    expect([...storage.values()].join()).not.toContain('private words')
  })

  it('tells somebody offline to keep the tab open', () => {
    expect(renderToStaticMarkup(<SaveBanner state={{ kind: 'offline' }} onSave={vi.fn()} onSettle={vi.fn()} />)).toContain('Offline — keep tab open to sync')
  })
})

describe('the question fields', () => {
  const draw = (definition: ReturnType<typeof aDefinition>, typed = {}) =>
    renderToStaticMarkup(<AnswerForm reading={readAnswers(definition, typed, '2026-03-01')} typed={typed} showsProblems onChange={vi.fn()} files={() => 'files'} />)

  it.each(QUESTION_KINDS)('draws a %s question', (kind) => {
    expect(draw(aDefinition([{ ...blankQuestion(kind, 'q'), label: 'The question' }]))).toContain('The question')
  })

  it('puts what the ends of a scale mean under its points, and “Not applicable” after them', () => {
    const scale = { ...blankQuestion('likert_scale', 'q'), label: 'How was it?', min_label: 'Bad', max_label: 'Good', allow_na: true } as Question
    const page = draw(aDefinition([scale]))
    expect(page).toContain('aria-label="How was it? (1 is “Bad”, 5 is “Good”)"')
    expect(page).toMatch(/value="5".*Bad.*Good.*Not applicable/s)
    expect(page.match(/type="radio"/g)).toHaveLength(6)
  })

  it('draws a grid as cards when its headings are too long or too many for a table', () => {
    const grid = (labels: string[]) => ({ ...blankQuestion('matrix_grid', 'q'), label: 'How often?', columns: labels.map((label, index) => ({ id: `c${index}`, label })) }) as Question
    expect(draw(aDefinition([grid(['Never', 'Weekly', 'Daily'])]))).toContain('@lg:contents')
    expect(draw(aDefinition([grid(['1', '2', '3', '4', '5', '6'])]))).toContain('@2xl:contents')
    expect(draw(aDefinition([grid(['Never', 'Only when somebody asks'])]))).not.toContain('contents')
    expect(draw(aDefinition([grid(['1', '2', '3', '4', '5', '6', '7', '8'])]))).not.toContain('contents')
  })

  it('marks what may be left out, for the eye and for screen readers', () => {
    const page = draw(aDefinition([aText('must'), aText('may', { required: false })]))
    expect(page.match(/>Optional</g)).toHaveLength(1)
    expect(page).toMatch(/<legend[^>]*>Write may \(optional\)<\/legend>/)
  })

  it('shows a repeated answer as text and never as markup', () => {
    const definition = aDefinition([aText('name'), aText('next', { label: 'Hello {{name}}' })])
    const page = draw(definition, { name: '<img src=x onerror=alert(1)>' })
    expect(page).toContain('Hello &lt;img')
    expect(page).not.toContain('<img')
  })

  const clearButton = (page: string) => page.match(/<button[^>]*aria-label="Clear this answer"[^>]*>/)?.[0]

  it('lets an optional choice be taken back', () => {
    expect(draw(aDefinition([aChoice('q', { required: false })]), { q: 'yes' })).toContain('Clear this answer')
    expect(draw(aDefinition([aChoice('q')]), { q: 'yes' })).not.toContain('Clear this answer')
  })

  it.each([
    ['matrix_grid', { row: 'column' }],
    ['consent_acknowledgment', { accepted: false }],
  ] as const)('lets an optional %s be taken back once it is answered', (kind, answer) => {
    const definition = aDefinition([{ ...blankQuestion(kind, 'q'), label: 'The question', required: false }])
    expect(clearButton(draw(definition, { q: answer }))).not.toContain('invisible')
    expect(clearButton(draw(definition, { q: {} }))).toContain('invisible')
    expect(readAnswers(definition, { q: {} }, '2026-03-01').problems).toEqual({})
  })
})

describe('a record that is gone', () => {
  it('says so in place of old text', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const keys = surveysKeys(signedInUser.sessionEpoch)
    await client.prefetchQuery({ queryKey: keys.campaign('campaign-1'), queryFn: () => Promise.reject(new NotFoundError()) })
    const page = renderToStaticMarkup(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/surveys/campaigns/campaign-1']}>
          <Routes>
            <Route path="/surveys/campaigns/:campaignId" element={<CampaignPage />} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(page).not.toContain('Open campaign')
  })
})

describe('the figures of the system', () => {
  const offer = (...figures: { key: string; label: string; words: string }[]) =>
    within((client, keys) => client.setQueryData(keys.figures, figures), <FigureSelect to="the introduction" onAdd={() => undefined} />)

  it('are offered beside a text once there are any', () => {
    expect(offer({ key: 'helped_people', label: 'People helped', words: '1,234' })).toContain('Add a figure from the system')
    expect(offer()).toBe('')
  })

  const note = (introduction: string, state: Partial<ComponentProps<typeof FiguresNote>>) =>
    renderToStaticMarkup(<FiguresNote definition={{ ...aDefinition(), introduction }} figures={undefined} failed={false} busy={false} retry={() => undefined} {...state} />)

  it('explains the braces in a preview while the numbers are missing', () => {
    expect(note('We help {helped_people}.', {})).toContain('Loading the system’s figures')
    expect(note('We help {helped_people}.', { failed: true })).toMatch(/could not be loaded.*Try again/)
    expect(note('We help {helped_people}.', { figures: [] })).toBe('')
    expect(note('We help people.', { failed: true })).toBe('')
  })
})
