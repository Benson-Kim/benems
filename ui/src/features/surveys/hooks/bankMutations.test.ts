import { beforeEach, describe, expect, it, vi } from 'vitest'
import { hookOnce } from '@/lib/records/testHooks'
import { surveysApi } from '../api/surveysApi'
import type { BankItem } from '../api/types'
import { aChoice } from '../testRecords'
import { useBankMutations } from './useSurveysWrite'

const item: BankItem = {
  id: 'item-1',
  version: 3,
  name: 'Safety',
  kind: 'single_select',
  latest_number: 1,
  latest_version_id: 'version-1',
  question: aChoice('q1'),
  archived_at: null,
  archive_reason: '',
  updated_at: '2026-01-05T08:00:00Z',
  scope_type: 'ORGANIZATION',
  scope_id: null,
}

describe('editing a question in the bank', () => {
  beforeEach(() => vi.restoreAllMocks())

  const editing = async (changes: Parameters<ReturnType<typeof useBankMutations>['edit']>[1]) => {
    const rename = vi.spyOn(surveysApi, 'renameBankItem').mockResolvedValue({ ...item, version: 4 })
    const reword = vi.spyOn(surveysApi, 'rewordBankItem').mockResolvedValue({ ...item, version: 5 })
    const { edit } = hookOnce(() => useBankMutations())
    const saved = await new Promise<BankItem>((resolve) => edit(item, changes, resolve))
    return { rename, reword, saved }
  }

  it('saves a new name and a new wording as one, the second against the result of the first', async () => {
    const question = aChoice('q1', { label: 'Other' })
    const { rename, reword, saved } = await editing({ name: 'Home', question })
    expect(rename).toHaveBeenCalledWith('item-1', 'Home', expect.objectContaining({ version: 3 }))
    expect(reword).toHaveBeenCalledWith('item-1', question, expect.objectContaining({ version: 4 }))
    expect(saved.version).toBe(5)
  })

  it('makes no new version for a new name', async () => {
    const { reword } = await editing({ name: 'Home' })
    expect(reword).not.toHaveBeenCalled()
  })
})
