import { apiBaseUrl, isServerApiMode } from '@/lib/apiMode'
import { mockStaffApi } from './mockAdapter'
import { createTransport, segment, withQuery } from './transport'
import type { DecisionItem, StaffApi } from './types'

const PAGE_SIZE = 25
const CYCLES = '/scholarship-cycles'
const APPLICATIONS = '/scholarship-applications'
const AWARDS = '/scholarship-awards'

export function createStaffApi(baseUrl: string): StaffApi {
  const { read, create, change } = createTransport(baseUrl)
  const cycle = (id: string) => `${CYCLES}/${segment(id)}`
  const application = (id: string) => `${APPLICATIONS}/${segment(id)}`
  const award = (id: string) => `${AWARDS}/${segment(id)}`
  return {
    getSummary: (signal) => read('/scholarship-summary', signal),
    listCycles: (cursor, signal) => read(withQuery(CYCLES, { limit: PAGE_SIZE, cursor }), signal),
    getCycle: (id, signal) => read(cycle(id), signal),
    createCycle: (input, options) => create(CYCLES, input, options),
    updateCycle: (id, changes, options) => change('PATCH', cycle(id), changes, options),
    moveCycle: (id, action, options) => change('POST', `${cycle(id)}/state`, { action }, options),
    listApplications: (query, cursor, signal) =>
      read(
        withQuery(APPLICATIONS, {
          search: query.search.trim(),
          cycle_id: query.cycleId,
          state: query.state,
          sort: query.sort,
          limit: PAGE_SIZE,
          cursor,
        }),
        signal,
      ),
    getApplication: (id, signal) => read(application(id), signal),
    createApplication: (input, options) => create(APPLICATIONS, input, options),
    reviseApplication: (id, input, options) => change('PATCH', application(id), input, options),
    moveApplication: (id, step, options) => change('POST', `${application(id)}/transition`, step, options),
    reconsider: (id, input, options) => change('POST', `${application(id)}/reconsider`, input, options),
    listAssignments: (id, signal) => read(`${application(id)}/review-assignments`, signal),
    changeAssignment: (id, input, options) => change('POST', `${application(id)}/review-assignments`, input, options),
    declareConflict: (id, assignmentId, input, options) =>
      change('POST', `${application(id)}/review-assignments/${segment(assignmentId)}/conflict`, input, options),
    stepAway: (id, reason, options) => change('POST', `${application(id)}/conflict`, { reason }, options),
    submitReview: (assignmentId, input, options) =>
      change('POST', `/review-assignments/${segment(assignmentId)}/reviews`, input, options),
    listDecisions: async (id, signal) => (await read<{ items: DecisionItem[] }>(`${application(id)}/decisions`, signal)).items,
    recordDecision: (id, input, options) => change('POST', `${application(id)}/decisions`, input, options),
    listAwards: (filter, cursor, signal) =>
      read(withQuery(AWARDS, { state: filter.state, application_id: filter.applicationId, limit: PAGE_SIZE, cursor }), signal),
    getAward: (id, signal) => read(award(id), signal),
    createAward: (applicationId, terms, reason, options) =>
      change('POST', AWARDS, { application_id: applicationId, ...terms, reason }, options),
    updateAward: (id, changes, options) => change('PATCH', award(id), changes, options),
    moveAward: (id, action, reason, options) => change('POST', `${award(id)}/transition`, { action, reason }, options),
  }
}

export const staffApi: StaffApi = isServerApiMode ? createStaffApi(apiBaseUrl) : mockStaffApi
