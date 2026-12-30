import { expect, it, vi } from 'vitest'
import { aWrite, openForm, passCheck } from '@/lib/testFormState'
import { useWrite } from './useWrite'

const notify = vi.hoisted(() => vi.fn())
vi.mock('react', async (load) => ({
  ...(await import('@/lib/testFormState')).keepingState(await load()),
  useContext: () => ({ track: (work: unknown) => work, notify }),
}))
vi.mock('@/components/auth/useStepUpGate', async () => (await import('@/lib/testFormState')).checkThatWaits())

it('drops the messages of the last try, also in the panel, before the identity check, not after it', async () => {
  const form = openForm(() => useWrite('close the month'))
  const send = vi.fn(async () => 'saved')
  form().refuse('A reason is needed.')
  expect(form().error).toBe('A reason is needed.')

  form().save(aWrite(send))
  expect(send).not.toHaveBeenCalled()
  expect(form().error).toBeNull()
  expect(notify.mock.calls).toEqual([[null]])

  await passCheck()
  expect(send).toHaveBeenCalledOnce()
})
