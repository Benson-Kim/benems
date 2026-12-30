import { expect, it, vi } from 'vitest'
import { aWrite, openForm, passCheck } from '@/lib/testFormState'
import { useWrite } from './useWrite'

vi.mock('react', async (load) => (await import('@/lib/testFormState')).keepingState(await load()))
vi.mock('@/components/auth/useStepUpGate', async () => (await import('@/lib/testFormState')).checkThatWaits())

it('drops the message of the last try before the identity check, not after it', async () => {
  const form = openForm(() => useWrite('close the month'))
  const send = vi.fn(async () => 'saved')
  form().refuse('A reason is needed.')
  expect(form().error).toBe('A reason is needed.')

  form().save(aWrite(send))
  expect(send).not.toHaveBeenCalled()
  expect(form().error).toBeNull()

  await passCheck()
  expect(send).toHaveBeenCalledOnce()
})
