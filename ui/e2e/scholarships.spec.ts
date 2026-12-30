import { expect, test } from '@playwright/test'
import { browserOf, people } from './people'

test('correcting one of two dates settles the other', async ({ browser }) => {
  const { page, troubles } = await browserOf(browser, people().arranger)
  // A name is taken once, and the database may stay for the next run
  const name = `Two dates ${Date.now()}`
  await page.goto('/scholarships')
  await page.getByRole('button', { name: 'Manage cycles' }).click()
  await page.getByRole('button', { name: 'New cycle' }).click()
  const form = page.getByRole('form', { name: 'New cycle' })
  const opens = form.getByRole('textbox', { name: 'Opens on' })
  const closes = form.getByRole('textbox', { name: 'Closes on' })
  const save = form.getByRole('button', { name: 'Save cycle' })
  const problem = form.getByRole('alert')
  await form.getByLabel('Name').fill(name)

  await opens.fill('01022027')
  await closes.fill('01012027')
  await save.click()
  await expect(problem).toHaveText(['Choose 01 Feb 2027 or later'])

  await test.step('an accepted date that no longer fits is refused with a reason', async () => {
    await opens.fill('')
    await expect(problem).toHaveCount(0)
    await opens.fill('01022027')
    await save.click()
    await expect(problem).toHaveText(['A cycle cannot close before it opens.', 'Choose 01 Feb 2027 or later'])
  })

  await test.step('a refused date that fits again is saved as it stands', async () => {
    await closes.fill('02012027')
    await expect(problem.last()).toHaveText('Choose 01 Feb 2027 or later')
    await opens.fill('01122026')
    await expect(closes).toHaveValue('02 / 01 / 2027')
    await save.click()
    await expect(form).toHaveCount(0)
    await expect(page.getByRole('listitem').filter({ hasText: name })).toContainText('02 Jan 2027')
  })

  expect(troubles).toEqual([])
  await page.context().close()
})
