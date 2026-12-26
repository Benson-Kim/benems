import { expect, it } from 'vitest'
import { receiptProblem } from './receipts'

const file = { id: 'f', file_name: 'r.pdf', refusal: null }

it('says why a receipt was refused, and nothing while it is still being checked', () => {
  expect(receiptProblem({ ...file, status: 'rejected', refusal: 'password_protected' })).toMatch(/password/)
  expect(receiptProblem({ ...file, status: 'rejected', refusal: 'something_new' })).toMatch(/did not pass/)
  expect(receiptProblem({ ...file, status: 'failed' })).toMatch(/could not be checked/)
  expect(receiptProblem({ ...file, status: 'processing' })).toBeNull()
  expect(receiptProblem({ ...file, status: 'available' })).toBeNull()
})
