import { expect, test, type Locator, type Page } from '@playwright/test'
import type { Question } from '../src/features/surveys/api/types'
import { aChoice, aDefinition, aText } from '../src/features/surveys/testRecords'
import { openSurvey } from './ownSurvey'
import { browserOf, people } from './people'

test.describe.configure({ mode: 'serial' })

const code = `CHECK-${Date.now()}`
const title = `Monthly check-in ${code}`
let author: Page
let graduate: Page
let text: Locator
let tools: Locator
const troubles: string[][] = []

test.beforeAll(async ({ browser }) => {
  const one = await browserOf(browser, people().author)
  const two = await browserOf(browser, people().graduate)
  author = one.page
  graduate = two.page
  troubles.push(one.troubles, two.troubles)
  await author.context().grantPermissions(['clipboard-read', 'clipboard-write'])
  text = author.getByRole('textbox', { name: 'Introduction' })
  tools = author.getByRole('toolbar', { name: 'Formatting' })
})

test.afterAll(async () => {
  await author?.context().close()
  await graduate?.context().close()
})

const tool = (name: string) => tools.getByRole('button', { name, exact: true })
const press = (keys: string) => author.keyboard.press(keys)
const write = (words: string) => author.keyboard.type(words)

async function startSurvey(itsCode: string, itsTitle: string): Promise<void> {
  await author.goto('/surveys')
  await author.getByRole('button', { name: 'New survey' }).click()
  const form = author.getByRole('dialog', { name: 'New survey' })
  await form.getByLabel('Code').fill(itsCode)
  await form.getByLabel('Title, as people answering see it').fill(itsTitle)
  await form.getByRole('button', { name: 'Add survey' }).click()
  await expect(tool('Heading')).toBeVisible()
}

test('an author formats the introduction with the keyboard alone', async () => {
  await startSurvey(code, title)
  await author.getByLabel('Title', { exact: true }).focus()
  await press('Tab')
  await expect(tool('Heading')).toBeFocused()
  await press('End')
  await expect(tool('Link')).toBeFocused()
  await press('ArrowRight')
  await expect(tool('Heading')).toBeFocused()
  await press('Enter')
  await expect(tool('Heading')).toHaveAttribute('aria-pressed', 'true')
  await press('Tab')
  await expect(text).toBeFocused()
  await write('Welcome')
  await press('Enter')
  await write('We support {awarded_students} graduates. ')
  await press('Control+b')
  await write('Thank you.')
  await press('Control+b')
  await press('Enter')
  await write('1. Be honest')
  await press('Enter')
  await write('Take ')
  await press('Control+i')
  await write('your time')
  await press('Control+i')
  await press('Enter')
  await press('Tab')
  await write('Ten minutes')

  await expect(text.getByRole('heading', { name: 'Welcome', level: 2 })).toBeVisible()
  await expect(text.locator('strong')).toHaveText('Thank you.')
  await expect(text.locator('ol > li > ol > li')).toHaveText('Ten minutes')
  await expect(text.locator('.figure-chip')).toHaveText('{awarded_students}')
})

test('Tab moves an item inwards three levels, and then leaves the text', async () => {
  await press('Enter')
  await press('Tab')
  await write('With a break')
  await expect(text.locator('ol ol ol > li')).toHaveText('With a break')
  await press('Enter')
  await press('Tab')
  await expect(text).not.toBeFocused()
  await press('Shift+Tab')
  await expect(text).toBeFocused()
})

test('a link is added, changed and refused through its dialog', async () => {
  await press('Enter')
  await press('Enter')
  await press('Enter')
  await press('Control+k')
  const dialog = author.getByRole('dialog', { name: 'Add a link' })
  await dialog.getByLabel('Web or email address').fill('javascript:alert(1)')
  await press('Enter')
  await expect(dialog.getByRole('alert')).toBeVisible()
  await dialog.getByLabel('Web or email address').fill('help@example.org')
  await press('Enter')
  await expect(dialog).toBeHidden()
  await expect(text).toBeFocused()
  await expect(text.locator('a')).toHaveAttribute('href', 'mailto:help@example.org')
  await expect(text.locator('a')).toHaveText('help@example.org')
})

test('a figure from the list lands at the cursor', async () => {
  await text.getByText('Be honest').click()
  await press('End')
  await write(', all ')
  await author.getByRole('button', { name: 'Add a figure from the system to the introduction' }).click()
  await author.getByRole('option', { name: /scholarship/i }).first().click()
  await expect(text.getByText('Be honest, all')).toContainText(/all \{awarded_students\}$/)
  await expect(text).toBeFocused()
})

test('pasting brings in words only, and formatting only from the editor itself', async () => {
  await press('Control+End')
  await press('Enter')
  await author.evaluate(() =>
    navigator.clipboard.write([new ClipboardItem({ 'text/html': new Blob(['<h2>Loud</h2><img src=x onerror=alert(1)>'], { type: 'text/html' }), 'text/plain': new Blob(['Loud words'], { type: 'text/plain' }) })]),
  )
  await press('Control+v')
  await expect(text.getByText('Loud words')).toBeVisible()
  await expect(text.locator('img')).toHaveCount(0)
  await expect(text.getByRole('heading')).toHaveCount(1)

  await text.getByText('Thank you.').dblclick()
  await press('Control+c')
  await press('Control+End')
  await press('Enter')
  await press('Control+v')
  await expect(text.locator('strong')).toHaveCount(2)
  await press('Control+z')
  await expect(text.locator('strong')).toHaveCount(1)
})

/** What the author wrote, with its figure filled in: nobody has an award here, which is given as a limit. */
async function readsTheIntroduction(page: Page | Locator): Promise<void> {
  await expect(page.getByRole('heading', { name: 'Welcome' })).toBeVisible()
  await expect(page.getByText('We support fewer than 5 graduates.')).toBeVisible()
  await expect(page.locator('strong').getByText('Thank you.')).toBeVisible()
  await expect(page.getByText('Be honest, all fewer than 5')).toBeVisible()
  await expect(page.getByText('Ten minutes')).toBeVisible()
  await expect(page.locator('ol ol ol > li')).toHaveText('With a break')
  await expect(page.getByRole('link', { name: /help@example\.org/ })).toHaveAttribute('href', 'mailto:help@example.org')
}

test('“Try it” shows it as people will read it, and it is kept', async () => {
  await author.getByRole('button', { name: 'Try it' }).click()
  const preview = author.getByRole('dialog', { name: title })
  await readsTheIntroduction(preview)
  await preview.getByRole('button', { name: 'Close' }).last().click()

  for (const asked of ['Are you studying?', 'Do you live at home?']) {
    await author.getByRole('button', { name: 'New question' }).click()
    const question = author.getByRole('dialog', { name: 'New question' })
    await question.getByRole('textbox', { name: /^Question/ }).fill(asked)
    await question.getByLabel('Text of option 1').fill('Yes')
    await question.getByLabel('Text of option 2').fill('No')
    await question.getByRole('button', { name: 'Add question' }).click()
  }
  await author.getByRole('button', { name: 'Start a step at question 2' }).click()
  await author.getByLabel('Title of step 1').fill('Your studies')
  await author.getByLabel('Title of step 2').fill('Your home')
  await author.getByRole('button', { name: 'Save draft' }).click()
  await expect(author.getByText('The draft is saved.')).toBeVisible()
  await author.reload()
  await expect(text.locator('ol ol ol > li')).toHaveText('With a break')
  await expect(author.getByText('Draft, saved.')).toBeVisible()
  await expect(author.getByLabel('Title of step 2')).toHaveValue('Your home')
})

/** Playwright's own click may scroll the page first, which a person's press does not. */
const pressInPlace = (button: Locator) =>
  button.evaluate((found: HTMLElement) => {
    found.focus({ preventScroll: true })
    found.click()
  })
const scrolledBy = (page: Page) => page.locator('main').evaluate((found) => Math.round(found.scrollTop))

test('the ways to add a question stay in view while the author scrolls', async () => {
  const before = author.viewportSize()
  for (const [width, height] of [
    [1280, 500],
    [360, 640],
  ]) {
    await author.setViewportSize({ width, height })
    await author.locator('main').evaluate((page) => page.scrollTo({ top: page.scrollHeight, behavior: 'instant' }))
    await expect(author.getByRole('heading', { name: title, level: 1 })).not.toBeInViewport()
    await expect(author.getByLabel('Title', { exact: true })).not.toBeInViewport()
    await expect(author.getByRole('heading', { name: 'Questions (2)' })).toBeInViewport({ ratio: 1 })
    await expect(author.getByRole('button', { name: 'From the bank' })).toBeInViewport({ ratio: 1 })
    const place = await scrolledBy(author)
    await pressInPlace(author.getByRole('button', { name: 'New question' }))
    await author.getByRole('dialog', { name: 'New question' }).getByRole('button', { name: 'Cancel' }).click()
    await expect(author.getByRole('dialog')).toHaveCount(0)
    await expect(author.getByRole('button', { name: 'New question' })).toBeFocused()
    expect(await scrolledBy(author)).toBe(place)
  }
  if (before) await author.setViewportSize(before)
})

test('a graduate reads it with the figure filled in', async () => {
  await author.getByRole('button', { name: 'Publish', exact: true }).click()
  await author.getByRole('dialog', { name: /^Publish/ }).getByRole('button', { name: 'Publish' }).click()
  await expect(author.getByText('Any change starts a new draft.')).toBeVisible()
  await author.goto('/surveys?view=campaigns')
  await author.getByRole('button', { name: 'New campaign' }).click()
  const form = author.getByRole('dialog', { name: 'New campaign' })
  await form.getByRole('button', { name: 'Survey', exact: true }).click()
  await author.getByRole('option', { name: new RegExp(title) }).click()
  await form.getByLabel('Title, as people answering see it').fill(title)
  await form.getByRole('button', { name: 'Save' }).click()
  await author.getByRole('button', { name: 'Open campaign' }).click()
  await author.getByRole('dialog', { name: /^Open/ }).getByRole('button', { name: 'Open campaign' }).click()
  await expect(author.getByRole('button', { name: 'Close campaign' })).toBeVisible()

  const loaded: string[] = []
  graduate.on('request', (request) => loaded.push(request.url()))
  await graduate.goto('/my/surveys')
  await graduate.getByRole('link', { name: new RegExp(title) }).click()
  await readsTheIntroduction(graduate)
  expect(loaded.filter((address) => /editor/i.test(address))).toEqual([])
})

const nextStep = () => graduate.getByRole('button', { name: 'Next' })
const sendAnswers = () => graduate.locator('#survey-top').getByRole('button', { name: 'Send answers' })
const sendQuestion = () => graduate.getByRole('dialog', { name: 'Send your answers?' })
const stepHeading = (name: string) => graduate.getByRole('heading', { name })
const pick = (question: string, words: string) => graduate.getByRole('radiogroup', { name: question }).getByText(words, { exact: true }).click()
/** A press that follows a new step at once is taken for the second half of a double press. */
const afterAMoment = () => graduate.waitForTimeout(1000)
/** Both presses land on the button, as they do on a page long enough for it to stay in place. */
const pressTwice = (button: Locator) =>
  button.evaluate(async (found: HTMLElement) => {
    found.click()
    await new Promise((resolve) => setTimeout(resolve, 100))
    found.click()
  })
async function sendForGood(): Promise<void> {
  await sendAnswers().click()
  await afterAMoment()
  await sendQuestion().getByRole('button', { name: 'Send answers' }).click()
  await expect(graduate.getByText('Your answers have been sent')).toBeVisible()
}

test('a graduate answers one step at a time, and cannot pass a question by mistake', async () => {
  await expect(stepHeading('Step 1 of 2: Your studies')).toBeVisible()
  await nextStep().click()
  await expect(graduate.getByRole('group', { name: 'Are you studying?' })).toBeFocused()

  await pick('Are you studying?', 'Yes')
  await nextStep().click()
  await expect(stepHeading('Step 2 of 2: Your home')).toBeFocused()
  await expect(stepHeading('Step 2 of 2: Your home')).toBeInViewport()
  await expect(graduate.getByRole('heading', { name: 'Welcome' })).toHaveCount(0)
  await expect(graduate.getByText('Draft saved')).toBeVisible()

  await graduate.reload()
  await expect(stepHeading('Step 2 of 2: Your home')).toBeVisible()
  await graduate.getByRole('button', { name: 'Back' }).click()
  await expect(graduate.getByRole('radio', { name: 'Yes' })).toBeChecked()
  await graduate.getByRole('button', { name: 'Step 2: Your home' }).click()
  await pick('Do you live at home?', 'No')
  await afterAMoment()
  await sendForGood()
})

const titled = (...steps: [title: string, first: string][]) => steps.map(([title, first_question]) => ({ title, first_question }))

test('a double press goes one step on, and never sends', async () => {
  const questions = [aChoice('first'), aText('hobby', { required: false }), aText('wish', { required: false })]
  const { calls } = await openSurvey(graduate, { definition: { ...aDefinition(questions), steps: titled(['One', 'first'], ['Two', 'hobby'], ['Three', 'wish']) } })
  await pick('Choose first', 'Yes')
  await pressTwice(nextStep())
  await expect(stepHeading('Step 2 of 3: Two')).toBeVisible()
  await afterAMoment()
  await pressTwice(nextStep())
  await expect(stepHeading('Step 3 of 3: Three')).toBeVisible()
  await afterAMoment()
  await sendAnswers().dblclick()
  await afterAMoment()
  await expect(sendQuestion()).toBeVisible()
  await sendQuestion().getByRole('button', { name: 'Go back' }).click()
  await expect(sendQuestion()).toBeHidden()
  await afterAMoment()
  expect(calls.filter(({ kind }) => kind === 'send')).toEqual([])
  await sendForGood()
  expect(calls.at(-1)).toEqual({ kind: 'send', answers: { first: 'yes' } })
})

test('going back from the last question before sending leaves the page where it was', async () => {
  const before = graduate.viewportSize()
  await graduate.setViewportSize({ width: 1280, height: 600 })
  await openSurvey(graduate, { definition: aDefinition(Array.from({ length: 12 }, (_, place) => aText(`wish${place}`, { required: false }))) })
  await expect(sendAnswers()).toBeVisible()
  await graduate.locator('main').evaluate((page) => page.scrollTo({ top: 400, behavior: 'instant' }))
  await afterAMoment()
  const place = await scrolledBy(graduate)
  expect(place).toBeGreaterThan(200)
  await pressInPlace(sendAnswers())
  await afterAMoment()
  await sendQuestion().getByRole('button', { name: 'Go back' }).click()
  await expect(sendQuestion()).toBeHidden()
  await expect(sendAnswers()).toBeFocused()
  expect(await scrolledBy(graduate)).toBe(place)
  if (before) await graduate.setViewportSize(before)
})

test('pressing on every half second gets through steps already answered', async () => {
  const names = ['One', 'Two', 'Three', 'Four']
  await openSurvey(graduate, { definition: { ...aDefinition(names.map((name) => aText(name, { required: false }))), steps: titled(...names.map((name): [string, string] => [name, name])) } })
  await expect(stepHeading('Step 1 of 4: One')).toBeVisible()
  const presses = await nextStep().evaluate(async (button: HTMLElement) => {
    let count = 0
    while (count < 12 && !document.getElementById('survey-step')?.textContent?.includes('Step 3')) {
      button.click()
      count += 1
      await new Promise((resolve) => setTimeout(resolve, 500))
    }
    return count
  })
  expect(presses).toBeGreaterThan(2)
  expect(presses).toBeLessThan(7)
  await expect(stepHeading('Step 3 of 4: Three')).toBeVisible()
})

test('the question before sending closes when the answers were changed elsewhere, and the page says so', async () => {
  const { answerElsewhere } = await openSurvey(graduate, { definition: aDefinition([aText('home')]) })
  await graduate.getByRole('textbox', { name: 'Write home' }).fill('With my aunt')
  const release = answerElsewhere({ home: 'In a hostel' })
  await sendAnswers().click()
  await expect(sendQuestion()).toBeVisible()
  release()
  await expect(sendQuestion()).toBeHidden()
  await expect(graduate.getByText('You also answered this survey in another tab')).toBeVisible()
  await expect(graduate.getByRole('alert').filter({ hasText: 'You also answered' })).toBeFocused()
})

test('a date that stops being valid at midnight is shown in place of sending', async () => {
  const late = await graduate.context().newPage()
  // Always ahead of the real time: access that starts after the page's own clock does not count yet
  const isoIn = (days: number) => new Date(Date.now() + days * 86_400_000).toISOString().slice(0, 10)
  const today = isoIn(1)
  await late.clock.install({ time: new Date(`${today}T20:30:00Z`) })
  const day: Question = { ...aText('day'), kind: 'date', label: 'Which day?', earliest: { on: '', days_from_today: 0 }, latest: null }
  const { calls } = await openSurvey(late, { today, closes_on: isoIn(20), definition: aDefinition([day, aText('wish', { required: false })]), answers: { day: today } })
  await late.locator('#survey-top').getByRole('button', { name: 'Send answers' }).click()
  const question = late.getByRole('dialog', { name: 'Send your answers?' })
  await expect(question).toBeVisible()
  await late.clock.fastForward('01:00:00')
  await question.getByRole('button', { name: 'Send answers' }).click()
  await expect(question).toBeHidden()
  await expect(late.getByText('This date is too early.')).toBeVisible()
  await expect(late.getByRole('group', { name: 'Which day?' })).toBeFocused()
  expect(calls.filter(({ kind }) => kind === 'send')).toEqual([])
  await late.close()
})

/** The page takes its warning up and away a moment after it shows that a file is on its way or stopped. */
const expectWarningBeforeLeaving = (isWarning: boolean) =>
  expect.poll(() => graduate.evaluate(() => !window.dispatchEvent(new Event('beforeunload', { cancelable: true })))).toBe(isWarning)

test('a file on its way holds the step until it is there or stopped', async () => {
  const letter: Question = { ...aText('letter', { required: false }), kind: 'evidence_reference', max_files: 2 }
  const { calls, takeFiles } = await openSurvey(graduate, { definition: { ...aDefinition([aChoice('first'), letter]), steps: titled(['One', 'first'], ['Two', 'letter']) }, answers: { first: 'yes' } })
  const add = () => graduate.locator('input[type=file]').setInputFiles({ name: 'letter.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.7\n%%EOF\n') })
  const ways = [sendAnswers(), graduate.getByRole('button', { name: 'Back' }), graduate.getByRole('button', { name: 'Step 1: One' })]
  await expect(stepHeading('Step 2 of 2: Two')).toBeVisible()

  await add()
  await expect(graduate.getByText('Your file is still being added.')).toBeVisible()
  for (const way of ways) await expect(way).toBeDisabled()
  await expectWarningBeforeLeaving(true)
  await graduate.getByRole('button', { name: 'Stop adding this file' }).click()
  await expect(graduate.locator('input[type=file]')).toBeFocused()
  await expectWarningBeforeLeaving(false)
  for (const way of ways) await expect(way).toBeEnabled()
  await expect(graduate.getByRole('button', { name: /^Remove/ })).toHaveCount(0)

  await add()
  for (const way of ways) await expect(way).toBeDisabled()
  takeFiles()
  await expect(graduate.getByRole('button', { name: 'Remove letter.pdf' })).toBeVisible()
  await sendForGood()
  expect(calls.at(-1)).toEqual({ kind: 'send', answers: { first: 'yes', letter: [expect.any(String)] } })
})

test('a link asks before it ends a file on its way', async () => {
  const letter: Question = { ...aText('letter', { required: false }), kind: 'evidence_reference', max_files: 2 }
  const start = async () => {
    const stage = await openSurvey(graduate, { definition: aDefinition([letter]) })
    await graduate.locator('input[type=file]').setInputFiles({ name: 'letter.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF-1.7\n%%EOF\n') })
    await expect(graduate.getByText('Your file is still being added.')).toBeVisible()
    await expectWarningBeforeLeaving(true)
    return stage
  }
  const away = graduate.locator('main').getByRole('link', { name: 'My surveys' })
  const asking = graduate.getByRole('dialog', { name: 'Leave without your file?' })

  const { takeFiles } = await start()
  await away.click()
  await asking.getByRole('button', { name: 'Stay here' }).click()
  await expect(asking).toBeHidden()
  await expect(graduate.getByText('Your file is still being added.')).toBeVisible()
  await away.click()
  await expect(asking).toBeVisible()
  takeFiles()
  await expect(asking).toBeHidden()
  await expect(graduate.getByRole('button', { name: 'Remove letter.pdf' })).toBeVisible()

  await start()
  await away.click()
  await asking.getByRole('button', { name: 'Leave' }).click()
  await expect(graduate).toHaveURL(/\/my\/surveys$/)
})

test('a step that appears after a try to send does not open with its questions marked', async () => {
  const definition = { ...aDefinition([aChoice('first'), aText('home'), aText('follow')]), steps: titled(['One', 'first'], ['Two', 'home'], ['Three', 'follow']) }
  await openSurvey(graduate, { definition, answers: { first: 'no' } })
  await afterAMoment()
  await sendAnswers().click()
  await expect(graduate.getByText('Answer this question.')).toBeVisible()
  await expect(sendQuestion()).toBeHidden()
  await graduate.getByRole('button', { name: 'Back' }).click()
  await pick('Choose first', 'Yes')
  await afterAMoment()
  await nextStep().click()
  await graduate.getByRole('textbox', { name: 'Write home' }).fill('With my aunt')
  await afterAMoment()
  await nextStep().click()
  await expect(stepHeading('Step 3 of 3: Three')).toBeVisible()
  await expect(graduate.getByText('Answer this question.')).toHaveCount(0)
})

test('the filled shape slides to the chosen option, and every control has one height', async () => {
  const options = (...labels: string[]) => labels.map((label, place) => ({ id: `o${place}`, label }))
  const choice: Question = { ...aChoice('home'), options: options('At home', 'With family', 'In a hostel', 'Somewhere else') }
  const rows: Question = { ...aChoice('plan', { required: false }), options: options('I have a clear plan for the next year', 'I have some ideas and would like to talk about them', 'Not yet') }
  const scale: Question = { ...aText('mood'), kind: 'likert_scale', label: 'How was it?', min_value: 1, max_value: 5, min_label: 'Bad', max_label: 'Good', allow_na: true }
  const grid: Question = { ...aText('grid'), kind: 'matrix_grid', label: 'Rate these', require_all_rows: true, rows: options('Food', 'Housing'), columns: options('Poor', 'Fair', 'Good') }
  const before = graduate.viewportSize()
  await openSurvey(graduate, { definition: aDefinition([choice, rows, scale, grid, aText('note')]) })
  const group = (name: string | RegExp) => graduate.getByRole('radiogroup', { name })
  const slidesTo = async (found: Locator, words: string) => {
    const option = found.locator('label').filter({ hasText: words })
    await option.click()
    const apart = () =>
      found.evaluate((all) => {
        const chosen = all.querySelector('label:has(:checked)')?.getBoundingClientRect()
        const marker = all.querySelector(':scope > [aria-hidden]')?.getBoundingClientRect()
        if (!chosen || !marker) return Infinity
        return Math.max(...(['left', 'top', 'width', 'height'] as const).map((side) => Math.abs(chosen[side] - marker[side])))
      })
    await expect.poll(apart).toBeLessThan(1)
    await expect(option.getByRole('radio')).toBeChecked()
  }
  /** In how many places the shape is seen before it rests. A jump has two at most. */
  const stepsOnTheWay = (found: Locator, words: string) =>
    found.evaluate(async (all, wanted) => {
      const option = [...all.querySelectorAll('label')].find((one) => one.textContent === wanted) as HTMLElement
      const marker = all.querySelector(':scope > [aria-hidden]') as HTMLElement
      const places = new Set<number>()
      option.click()
      for (let frame = 0; frame < 60; frame++) {
        await new Promise(requestAnimationFrame)
        places.add(Math.round(marker.getBoundingClientRect().left - option.getBoundingClientRect().left))
      }
      return places.size
    }, words)
  const heightOf = (found: Locator) => found.evaluate((one) => Math.round(one.getBoundingClientRect().height))

  for (const [width, height] of [
    [1280, 36],
    [360, 44],
  ]) {
    await graduate.setViewportSize({ width, height: 800 })
    await slidesTo(group('Choose home'), 'At home')
    await slidesTo(group('Choose home'), 'Somewhere else')
    await slidesTo(group('Choose plan'), 'Not yet')
    await slidesTo(group('Choose plan'), 'I have a clear plan')
    await slidesTo(group(/How was it/), '2')
    await slidesTo(group(/How was it/), '5')
    await slidesTo(group(/How was it/), 'Not applicable')
    await slidesTo(group('Food'), 'Poor')
    await slidesTo(group('Food'), 'Good')
    const alike = [group('Choose plan').locator('label').filter({ hasText: 'Not yet' }), group(/How was it/).locator('label').filter({ hasText: 'Not applicable' }), group(/How was it/).locator('div').first(), graduate.getByRole('textbox', { name: 'Write note' }), sendAnswers()]
    for (const control of alike) expect(await heightOf(control)).toBe(height)
  }
  expect(await heightOf(group('Choose home'))).toBeGreaterThan(44)
  expect(await stepsOnTheWay(group('Choose home'), 'In a hostel')).toBeGreaterThan(2)
  const card = graduate.getByRole('group', { name: 'Choose plan' })
  const tall = await heightOf(card)
  await graduate.getByRole('button', { name: 'Clear this answer' }).click()
  await expect(group('Choose plan').getByRole('radio', { checked: true })).toHaveCount(0)
  expect(await heightOf(card)).toBe(tall)
  await graduate.emulateMedia({ reducedMotion: 'reduce' })
  expect(await stepsOnTheWay(group('Choose home'), 'Somewhere else')).toBeLessThanOrEqual(2)
  await slidesTo(group('Choose home'), 'With family')
  await graduate.emulateMedia({ reducedMotion: null })
  if (before) await graduate.setViewportSize(before)
})

test('answering an optional question moves nothing, also when the question is long', async () => {
  const before = graduate.viewportSize()
  await graduate.setViewportSize({ width: 360, height: 800 })
  const clear = graduate.getByRole('button', { name: 'Clear this answer' })
  // Words of every length, so that one of them wraps differently once there is less room
  const questions = Array.from({ length: 12 }, (_, place) => aChoice(`q${place}`, { required: false, label: `Question ${place} asks ${'about it '.repeat(place + 2)}today?` }))
  await openSurvey(graduate, { definition: aDefinition(questions) })
  await expect(graduate.getByRole('radiogroup')).toHaveCount(12)
  await expect(clear).toHaveCount(0)
  const heights = () => graduate.locator('fieldset.survey-fields').evaluateAll((all) => all.map((one) => one.getBoundingClientRect().height))
  const unanswered = await heights()
  for (const { label } of questions) await pick(label, 'Yes')
  await expect(clear).toHaveCount(12)
  expect(await heights()).toEqual(unanswered)
  await clear.first().click()
  await expect(clear).toHaveCount(11)
  await expect(graduate.getByRole('group', { name: questions[0].label })).toBeFocused()
  if (before) await graduate.setViewportSize(before)
})

test('a long scale and the bars leave room on a small screen and when zoomed in', async () => {
  const scale: Question = { ...aText('mood'), kind: 'likert_scale', label: 'How was it?', min_value: 0, max_value: 10, min_label: 'Bad', max_label: 'Good', allow_na: false }
  const before = graduate.viewportSize()
  await graduate.setViewportSize({ width: 320, height: 640 })
  await openSurvey(graduate, { definition: { ...aDefinition([scale, aText('home')]), steps: titled(['One', 'mood'], ['Two', 'home']) } })
  await expect(stepHeading('Step 1 of 2: One')).toBeVisible()
  const sizes = (found: Locator) => found.evaluateAll((all) => all.map((one) => one.getBoundingClientRect()).map(({ width, height }) => Math.floor(Math.min(width, height))))
  expect(Math.min(...(await sizes(graduate.getByRole('radiogroup', { name: /How was it/ }).locator('label'))))).toBeGreaterThanOrEqual(24)
  expect(Math.min(...(await sizes(graduate.getByRole('button', { name: /^Step \d/ }))))).toBeGreaterThanOrEqual(24)
  const isPinned = () => nextStep().evaluate((button) => getComputedStyle(button.closest('.action-bar') as Element).position === 'sticky')
  expect(await isPinned()).toBe(true)
  await graduate.setViewportSize({ width: 320, height: 256 })
  expect(await isPinned()).toBe(false)
  if (before) await graduate.setViewportSize(before)
})

test('what is copied from an inner list keeps its formatting and its list', async () => {
  await startSurvey(`${code}-LISTS`, `Lists ${code}`)
  await text.click()
  await write('- One')
  await press('Enter')
  await press('Tab')
  await write('Two')
  await press('Enter')
  await press('Tab')
  await press('Control+b')
  await write('Three')
  await press('Control+b')
  await press('Enter')
  await write('Four')
  await press('Shift+ArrowUp')
  await press('Shift+Home')
  await press('Control+c')
  await press('ArrowRight')
  await press('Control+End')
  for (let step = 0; step < 4; step++) await press('Enter')
  await press('Control+v')
  const lists = author.locator('.ProseMirror > ul')
  await expect(lists).toHaveCount(2)
  await expect(lists.last().locator('li')).toHaveText(['Three', 'Four'])
  await expect(lists.last().locator('strong')).toHaveText('Three')
})

test('a list that would go too deep arrives on one level', async () => {
  await press('Control+a')
  await press('Control+x')
  await expect(text).toHaveText('')
  await write('- Outer')
  await press('Enter')
  await press('Tab')
  await write('Inner')
  await press('Enter')
  await press('Control+v')
  await expect(text.locator('p')).toHaveText(['Outer', 'Inner', 'One', 'Two', 'Three', 'Four', 'Three', 'Four'])
  await expect(text.locator('ul ul > li')).toHaveCount(7)
  await expect(text.locator('ul ul ul')).toHaveCount(0)
  await author.getByRole('button', { name: 'Save draft' }).click()
  await expect(author.getByText('The draft is saved.')).toBeVisible()
})

test('lines from elsewhere stay on the third level, and an item is copied with those inside it', async () => {
  await startSurvey(`${code}-LINES`, `Lines ${code}`)
  await text.click()
  await write('- One')
  await press('Enter')
  await press('Tab')
  await write('Two')
  await press('Enter')
  await press('Tab')
  await write('Three ')
  await author.evaluate(() => navigator.clipboard.writeText('and\nFour\nFive'))
  await press('Control+v')
  await expect(text.locator('ul ul ul > li')).toHaveText(['Three and', 'Four', 'Five'])

  for (let line = 0; line < 3; line++) await press('Shift+ArrowUp')
  await press('Shift+Home')
  await press('Control+c')
  await press('ArrowRight')
  for (let step = 0; step < 4; step++) await press('Enter')
  await press('Control+v')
  const lists = author.locator('.ProseMirror > ul')
  await expect(lists).toHaveCount(2)
  await expect(lists.last().locator(':scope > li > p')).toHaveText('Two')
  await expect(lists.last().locator('ul > li')).toHaveText(['Three and', 'Four', 'Five'])
  await author.getByRole('button', { name: 'Save draft' }).click()
  await expect(author.getByText('The draft is saved.')).toBeVisible()
})

test('a year at the start of a line stays a year', async () => {
  await text.click()
  await press('Control+a')
  await press('Delete')
  await write('2025. A good year')
  await press('Enter')
  await write('0. Nothing')
  await expect(text.locator('p')).toHaveText(['2025. A good year', '0. Nothing'])
  await press('Enter')
  await write('999. Last')
  await expect(text.locator('ol[start="999"] > li')).toHaveText('Last')
})

test('a copy is saved and changed like any other survey', async () => {
  const copied = `COPY-${Date.now()}`
  await startSurvey(copied, `Copied from ${copied}`)
  for (const itsTitle of ['First words', 'Second words']) {
    await author.getByLabel('Title', { exact: true }).fill(`${itsTitle} ${copied}`)
    await author.getByRole('button', { name: 'Save draft' }).click()
    await expect(author.getByRole('heading', { name: `${itsTitle} ${copied}`, level: 1 })).toBeVisible()
    await expect(author.getByText('Draft, saved.')).toBeVisible()
  }
  const original = author.url()
  await author.getByRole('button', { name: 'Make a copy' }).click()
  const form = author.getByRole('dialog', { name: /^Copy/ })
  await form.getByLabel('Code').fill(`${copied}-B`)
  await form.getByRole('button', { name: 'Make a copy' }).click()
  await expect(author.getByText(`${copied}-B`)).toBeVisible()
  expect(author.url()).not.toBe(original)

  await author.getByLabel('Title', { exact: true }).fill(`The copy ${copied}`)
  await author.getByRole('button', { name: 'Save draft' }).click()
  await expect(author.getByRole('heading', { name: `The copy ${copied}`, level: 1 })).toBeVisible()
  await expect(author.getByText('Load the latest and drop my changes')).toHaveCount(0)
})

test('a date that cannot be used holds the form, and is never dropped', async () => {
  await author.goto('/surveys?view=campaigns')
  await author.getByRole('button', { name: 'New campaign' }).click()
  const form = author.getByRole('dialog', { name: 'New campaign' })
  const day = form.getByLabel('Last day to answer')
  const save = form.getByRole('button', { name: 'Save' })
  for (const [typed, shown, reason] of [
    ['01012020', '01 / 01 / 2020', / or later$/],
    ['31022027', '31 / 02 / 2027', 'Enter a valid calendar date'],
    ['0101', '01 / 01', 'Finish this date, or clear it'],
  ] as const) {
    await day.fill(typed)
    await save.click()
    await expect(form.getByRole('alert')).toHaveText([reason])
    await expect(day).toHaveValue(shown)
    await expect(day).toBeFocused()
  }
  await day.fill('')
  await save.click()
  await expect(form.getByRole('alert')).toHaveText(['Give the campaign a title.'])
  await form.getByRole('button', { name: 'Cancel' }).click()
})

test('nothing on the way was refused by the page’s policy', () => {
  expect(troubles.flat()).toEqual([])
})
