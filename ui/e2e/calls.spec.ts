import { expect, test, type Page } from '@playwright/test'
import { addBrowser, browserOf, people, say } from './people'

test.describe.configure({ mode: 'serial' })

let caller: Page
let listener: Page
const troubles: string[][] = []

/** The address the open document was loaded from, which decides whether it may use a camera. */
const loadedFrom = (page: Page) => page.evaluate(() => new URL(performance.getEntriesByType('navigation')[0].name).pathname)

test.beforeAll(async ({ browser }) => {
  const one = await browserOf(browser, people().caller)
  const two = await browserOf(browser, people().listener)
  caller = one.page
  listener = two.page
  troubles.push(one.troubles, two.troubles)
})

test.afterAll(async () => {
  await caller?.context().close()
  await listener?.context().close()
})

test('a call that is started opens on a page of its own, and the others see it at once', async () => {
  await addBrowser(listener, 'Listener laptop')
  await addBrowser(caller, 'Caller laptop')
  await caller.getByRole('button', { name: 'New conversation' }).click()
  await caller.getByLabel('Find a person').fill('Tumaini')
  await caller.getByRole('button', { name: 'Tumaini Listener' }).click()
  await caller.getByRole('button', { name: 'Start', exact: true }).click()
  await say(caller, 'I will call you')
  await listener.getByRole('navigation', { name: 'Conversations' }).getByRole('link', { name: 'Zuri Caller' }).click()
  await expect(listener.getByText('I will call you')).toBeVisible()

  await caller.getByRole('button', { name: 'Start a call' }).click()
  await caller.getByLabel('What it is about (optional)').fill('Term dates')
  await caller.getByText('Let each person in from a waiting room').click()
  await caller.getByRole('button', { name: 'Start the call' }).click()
  await expect(caller).toHaveURL(/\/calls\/[0-9a-f-]{36}$/)
  await expect(caller.getByRole('heading', { name: 'Term dates' })).toBeVisible()
  await expect(caller.getByText('End-to-end encrypted', { exact: true })).toBeVisible()
  expect(await loadedFrom(caller)).toBe(new URL(caller.url()).pathname)
  await expect(listener.getByText('Term dates')).toBeVisible({ timeout: 5000 })
})

test('a guest waits to be let in, and can stop waiting', async () => {
  await listener.getByRole('link', { name: 'Join' }).click()
  await listener.getByRole('button', { name: 'Join the call' }).click()
  await expect(listener.getByText('You are in the waiting room')).toBeVisible()
  await listener.getByRole('button', { name: 'Stop waiting' }).click()
  await expect(listener.getByText('You left the call')).toBeVisible()
})

test('the host gets a token and the keys of the conversation before anything connects', async () => {
  const token = caller.waitForResponse((response) => response.url().endsWith('/join-token'))
  // It opens only after the worker of the call was given the keys
  const line = caller.waitForEvent('websocket', (socket) => socket.url().startsWith('wss://rtc.localhost'))
  await caller.getByRole('button', { name: 'Join the call' }).click()
  const { status, given } = await token.then(async (response) => ({ status: response.status(), given: (await response.json()) as { token: string } }))
  expect(status).toBe(201)
  const said = Buffer.from(given.token.split('.')[1], 'base64url').toString()
  for (const name of ['Zuri', 'Caller', '@']) expect(said).not.toContain(name)
  await line
})

test('leaving goes back to the conversation with a page that has no rights of a call', async () => {
  await listener.getByRole('link', { name: 'Back to the conversation' }).click()
  await expect(listener.getByText('I will call you')).toBeVisible()
  expect(await loadedFrom(listener)).toMatch(/^\/chat\//)
})

test('going elsewhere through the menu also ends the rights of a call', async () => {
  await caller.getByRole('link', { name: 'Conversations' }).first().click()
  await expect.poll(() => loadedFrom(caller)).toMatch(/^\/chat/)
})

test('nothing on the way was refused by the page’s policy', () => {
  expect(troubles.flat()).toEqual([])
})
