import { expect, test } from '@playwright/test'
import { browserOf, people } from './people'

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
