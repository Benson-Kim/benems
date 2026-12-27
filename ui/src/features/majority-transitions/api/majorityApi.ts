import { apiBaseUrl } from '@/lib/apiMode'
import { beneficiaryStore } from '@/lib/beneficiaryList'
import { createTransport, segment, withQuery } from '@/lib/records/transport'
import type { ChangeOptions, WriteOptions } from '@/lib/records/types'
import type { MajorityStatus } from '../model/words'
import type { ConsentInput, CursorPage, InviteInput, MajorityCase, OwnConsent, VerifyInput } from './types'

const PAGE_SIZE = 25

export function createMajorityApi(baseUrl: string) {
  const { read, create, change } = createTransport(baseUrl)
  const step = (id: string, name: string) => `/majority-transitions/${segment(id)}/${name}`
  return {
    listCases: (status: MajorityStatus | null, cursor: string | null, signal?: AbortSignal) =>
      read<CursorPage<MajorityCase>>(withQuery('/majority-transitions', { status, limit: PAGE_SIZE, cursor }), signal),
    verify: (id: string, input: VerifyInput, options: ChangeOptions) => change<MajorityCase>('POST', step(id, 'verify'), input, options),
    invite: (id: string, input: InviteInput, options: ChangeOptions) => change<MajorityCase>('POST', step(id, 'invite'), input, options),
    getOwnConsent: (signal?: AbortSignal) => read<OwnConsent>('/portal/adult-consent', signal),
    /** The account is linked to its record by the answer, so the portal looks again for whose record it shows. */
    findOwnRecord: () => beneficiaryStore.refresh(),
    giveConsent: (input: ConsentInput, options: WriteOptions) => create<OwnConsent>('/portal/adult-consent', input, options),
  }
}

export const majorityApi = createMajorityApi(apiBaseUrl)
