import { apiBaseUrl, isServerApiMode } from '@/lib/apiMode'
import { UserFacingError } from '@/lib/errors'
import { mockPortalApi } from './mockAdapter'
import { createTransport, segment, withQuery } from './transport'
import type { PortalAccess, PortalApi } from './types'

const PAGE_SIZE = 50
const MINE = '/me/scholarship-applications'
const RESULTS = '/portal/scholarship-applications'

export const PREVIEW_IS_READ_ONLY = 'Portal preview is read-only. Only the graduate can change their own records.'

export function createPortalApi(baseUrl: string): PortalApi {
  const { read, create, change } = createTransport(baseUrl)
  const mine = (id: string) => `${MINE}/${segment(id)}`
  return {
    listMine: (graduateId, cursor, signal) => read(withQuery(MINE, { graduate_id: graduateId, limit: PAGE_SIZE, cursor }), signal),
    getMine: (id, signal) => read(mine(id), signal),
    start: (access, input, options) => create(MINE, { graduate_id: access.graduateId, ...input }, options),
    revise: (_access, id, input, options) => change('PATCH', mine(id), input, options),
    move: (_access, id, step, options) => change('POST', `${mine(id)}/transition`, step, options),
    awardHistory: (id, cursor, signal) => read(withQuery(`${mine(id)}/award-history`, { limit: PAGE_SIZE, cursor }), signal),
    getEligibility: (id, signal) => read(`${RESULTS}/${segment(id)}/eligibility-summary`, signal),
    contest: (_access, id, input, options) => create(`${RESULTS}/${segment(id)}/contest`, input, options),
  }
}

function assertOwner(access: PortalAccess) {
  if (access.isPreview || !access.graduateId) throw new UserFacingError(PREVIEW_IS_READ_ONLY)
}

/** Refuses a previewer's write before any request leaves the browser. */
export function ownerOnly(api: PortalApi): PortalApi {
  return {
    ...api,
    start: async (access, input, options) => {
      assertOwner(access)
      return api.start(access, input, options)
    },
    revise: async (access, id, input, options) => {
      assertOwner(access)
      return api.revise(access, id, input, options)
    },
    move: async (access, id, step, options) => {
      assertOwner(access)
      return api.move(access, id, step, options)
    },
    contest: async (access, id, input, options) => {
      assertOwner(access)
      return api.contest(access, id, input, options)
    },
  }
}

export const portalApi: PortalApi = ownerOnly(isServerApiMode ? createPortalApi(apiBaseUrl) : mockPortalApi)
