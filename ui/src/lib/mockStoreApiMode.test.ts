import { describe, expect, it, vi } from 'vitest'
import { UserFacingError } from './errors'

vi.mock('./apiClient', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./apiClient')>()),
  isApiMode: true,
}))

describe('resetMockData in API mode', () => {
  it('refuses to reset, even for a system admin', async () => {
    const { resetMockData } = await import('./mockStore')
    expect(() => resetMockData()).toThrow(UserFacingError)
  })
})
