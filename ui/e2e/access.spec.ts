import { expect, test, type Page } from '@playwright/test'
import { browserOf, people, searchesOf } from './people'

/** Keeps the answer to one search back until the returned function is called. */
async function holdSearch(page: Page, text: string): Promise<() => void> {
  let release = () => {}
  const held = new Promise<void>((resolve) => (release = resolve))
  await page.route((url) => url.pathname.endsWith('/accounts') && url.searchParams.get('search') === text, async (route) => {
    await held
    await route.continue()
  })
  return release
}

test('a role is not given while its end date cannot be used', async ({ browser }) => {
  const { page, troubles } = await browserOf(browser, people().gatekeeper)
  await page.goto('/users')
  await page.getByRole('main').getByRole('link', { name: 'Grants' }).click()
  await page.getByRole('button', { name: 'Grant a role' }).click()
  const form = page.getByRole('dialog', { name: 'Grant a role' })
  const until = form.getByLabel('Last day (optional)')
  const save = form.getByRole('button', { name: 'Grant role' })
  await expect(save).toBeEnabled()

  await until.fill('01012020')
  await expect(form.getByRole('alert')).toHaveText(/ or later$/)
  await expect(save).toBeDisabled()
  await until.fill('0101')
  await form.getByLabel('Person', { exact: true }).focus()
  await expect(form.getByRole('alert')).toHaveText('Finish this date, or clear it')
  await expect(until).toHaveValue('01 / 01')
  await expect(save).toBeDisabled()
  await until.fill('')
  await expect(save).toBeEnabled()

  expect(troubles).toEqual([])
  await page.context().close()
})

test('an account is searched for when asked, and an old answer is not shown for a new text', async ({ browser }) => {
  const { page, troubles } = await browserOf(browser, people().finder)
  const sent = searchesOf(page, '/accounts')
  await page.goto('/access')
  await page.getByRole('button', { name: 'Grant a role' }).click()
  const form = page.getByRole('dialog', { name: 'Grant a role' })
  const person = form.getByLabel('Person', { exact: true })
  const result = form.getByRole('status')

  await person.pressSequentially('zuri cal', { delay: 40 })
  await page.waitForTimeout(800)
  expect(sent).toEqual([])
  await person.press('Enter')
  await expect(result).toHaveText(/ found\.$|are shown/)
  await expect(form.getByRole('alert')).toHaveCount(0)
  await person.pressSequentially('l')
  await expect(result).toHaveText('')
  await form.getByRole('button', { name: 'Find' }).click()
  await expect(result).toHaveText(/ found\.$|are shown/)
  expect(sent).toEqual(['zuri cal', 'zuri call'])

  await test.step('a search asked for during another runs after it', async () => {
    const answer = await holdSearch(page, 'zuri')
    await person.fill('zuri')
    await person.press('Enter')
    await person.fill('nobody by this name')
    await form.getByRole('button', { name: 'Searching…' }).click()
    await expect(result).toHaveText('')
    answer()
    await expect(result).toHaveText(/^No account matches/)
    expect(sent.slice(2)).toEqual(['zuri', 'nobody by this name'])
  })

  await test.step('a refused text keeps its message when an older answer arrives', async () => {
    const answer = await holdSearch(page, 'imani')
    await person.fill('imani')
    await person.press('Enter')
    await person.fill('im')
    await person.press('Enter')
    await expect(form.getByRole('alert')).toHaveText(/^Type at least 3 letters/)
    answer()
    await expect(form.getByRole('button', { name: 'Find' })).toBeVisible()
    await expect(form.getByRole('alert')).toHaveText(/^Type at least 3 letters/)
  })

  await person.fill('zuri caller')
  await person.press('Enter')
  await form.getByRole('button', { name: /^Zuri Caller/ }).first().click()
  await expect(form.getByRole('button', { name: 'Choose someone other than Zuri Caller' })).toBeFocused()

  await test.step('nothing waits any more once the form is closed', async () => {
    await form.getByRole('button', { name: 'Choose someone other than Zuri Caller' }).click()
    const before = sent.length
    const answer = await holdSearch(page, 'nia')
    await person.fill('nia')
    await person.press('Enter')
    await person.fill('furaha')
    await person.press('Enter')
    await form.getByRole('button', { name: 'Cancel' }).click()
    await expect(form).toHaveCount(0)
    const answered = page.waitForResponse(/\/accounts\?search=nia$/)
    answer()
    await answered
    await page.waitForTimeout(500)
    expect(sent.slice(before)).toEqual(['nia'])
  })

  expect(troubles).toEqual([])
  await page.context().close()
})

test('whoever gives access for one event types the account id', async ({ browser }) => {
  const { page, troubles } = await browserOf(browser, people().doorkeeper)
  await page.goto('/access')
  await page.getByRole('button', { name: 'Grant a role' }).click()
  const form = page.getByRole('dialog', { name: 'Grant a role' })
  await expect(form.getByRole('button', { name: 'Find' })).toHaveCount(0)
  const account = form.getByLabel('Account id')
  const save = form.getByRole('button', { name: 'Grant role' })
  await account.fill('3f2b8c1e')
  await save.click()
  await expect(form.getByRole('alert')).toHaveText('Enter the whole account id of the person.')
  await account.fill('3f2b8c1e-6a4d-4e2b-9c1f-0a1b2c3d4e5f')
  await save.click()
  await expect(form.getByRole('alert')).toHaveText('Choose a role.')
  expect(troubles).toEqual([])
  await page.context().close()
})
