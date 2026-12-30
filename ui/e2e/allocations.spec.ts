import { expect, test } from '@playwright/test'
import { browserOf, people, searchesOf } from './people'

test('a student is searched for with Enter or the button, and Enter does not save the form', async ({ browser }) => {
  const { page, troubles } = await browserOf(browser, people().drafter)
  const sent = searchesOf(page, '/student-choices')
  // Newer browsers answer with a promise once they have scrolled
  await page.addInitScript(() => {
    const scroll = Element.prototype.scrollIntoView
    Element.prototype.scrollIntoView = async function (this: Element, where) {
      scroll.call(this, where)
    } as typeof scroll
  })
  await page.goto('/missions')
  await page.getByRole('main').getByText(/^Trip \d+$/).first().click()
  await page.getByRole('tab', { name: 'Allocations' }).click()
  await page.getByRole('button', { name: 'Allocation', exact: true }).click()
  const form = page.getByRole('dialog', { name: 'New allocation' })
  const student = form.getByLabel('Find a student or schoolchild')
  const result = form.getByRole('status')

  await student.pressSequentially('zawadi', { delay: 40 })
  await page.waitForTimeout(800)
  expect(sent).toEqual([])
  await student.press('Enter')
  await expect(result).toHaveText(/ found\.$|are shown/)
  await expect(form.getByRole('alert')).toHaveCount(0)

  await student.fill('nobody by this name')
  await expect(result).toHaveText('')
  await form.getByRole('button', { name: 'Find', exact: true }).click()
  await expect(result).toHaveText('Nobody found.')
  expect(sent).toEqual(['zawadi', 'nobody by this name'])

  await form.getByRole('button', { name: 'Save draft' }).click()
  await expect(form.getByRole('alert')).toBeInViewport()
  await form.getByRole('button', { name: 'Cancel' }).click()
  await expect(form).toHaveCount(0)
  await expect(page.getByRole('tab', { name: 'Allocations' })).toBeVisible()
  expect(troubles).toEqual([])
  await page.context().close()
})
