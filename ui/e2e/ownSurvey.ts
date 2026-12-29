import type { Page, Route } from '@playwright/test'
import type { Answers, OwnSurvey } from '../src/features/surveys/api/types'
import { anOwnSurvey } from '../src/features/surveys/testRecords'
import type { StoredFile } from '../src/lib/records/files'

export interface Stage {
  /** What the page saved and sent, in order. */
  calls: { kind: 'save' | 'send'; answers: Answers }[]
  /** Lets the server take the files it has been keeping waiting. */
  takeFiles: () => void
  /** Another tab saves these answers. The next save from this page is refused once the function given back is called. */
  answerElsewhere: (answers: Answers) => () => void
}

/** Opens a survey that only this page knows, so that a test can choose its questions and how slow the server is. */
export async function openSurvey(page: Page, own: Partial<OwnSurvey>): Promise<Stage> {
  let survey = anOwnSurvey({ id: crypto.randomUUID(), today: '2026-12-29', closes_on: '2027-01-20', ...own })
  const files: StoredFile[] = []
  const calls: Stage['calls'] = []
  let takeFiles = () => {}
  const taken = new Promise<void>((resolve) => {
    takeFiles = resolve
  })

  let refusal: Promise<void> | null = null
  const answerElsewhere = (answers: Answers) => {
    let release = () => {}
    refusal = new Promise<void>((resolve) => {
      release = resolve
    })
    survey = { ...survey, answers, version: survey.version + 1 }
    return release
  }

  const answered = async (route: Route, kind: 'save' | 'send') => {
    if (refusal) {
      await refusal
      refusal = null
      return route.fulfill({ status: 409, json: { error: { code: 'version_conflict' } } })
    }
    const { answers } = route.request().postDataJSON() as { answers: Answers }
    calls.push({ kind, answers })
    survey = { ...survey, answers, version: survey.version + 1, ...(kind === 'send' ? { status: 'completed' as const, takes_answers: false } : {}) }
    return route.fulfill({ json: survey })
  }
  const path = `**/api/v1/portal/surveys/${survey.id}`
  await page.route(path, (route) => route.fulfill({ json: survey }))
  await page.route(`${path}/draft`, (route) => answered(route, 'save'))
  await page.route(`${path}/submit`, (route) => answered(route, 'send'))
  await page.route('**/api/v1/documents**', async (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: { items: files, next_cursor: null } })
    await taken
    const { file_name } = route.request().postDataJSON() as { file_name: string }
    const file: StoredFile = { id: crypto.randomUUID(), file_name, status: 'available', refusal: null }
    files.push(file)
    // The page may have stopped asking
    await route.fulfill({ status: 201, json: file }).catch(() => undefined)
  })
  await page.route('**/api/v1/documents/*', (route) => route.fulfill({ json: files.find(({ id }) => route.request().url().endsWith(id)) }))
  await page.goto(`/my/surveys/${survey.id}`)
  return { calls, takeFiles, answerElsewhere }
}
